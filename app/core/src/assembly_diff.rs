//! V6-43 产物 diff / 两次装配对照：nf-assembly-diff/1
//!
//! 取同一生产单两次 run（或两套做法/两个产物）、各自 hashes/形式 → 按对齐键（section/block id、card id、qa id，
//! 或 markdown 标题 section + 块级 Myers 锚定）对齐条目；changed 条目给 before/after 文本 + 行级 Myers 差异
//! （+/- hunks、a/b 起止与统计）+ source_refs/path；added/removed 明确；summary 一致；report_digest 可复算。
//! 报告可保存/复核/列出；`diff accept --side=from|to --confirm` 才写单独 acceptance 记录 + 交付指针；
//! 比较/保存本身绝不改交付指针；stale/被改的报告不得接受；旧报告/旧接受记录保留。
//!
//! 纪律：只读输入读取既有 run 产物/provenance、preview、card-deck、qa-set、projection-graph、output 文本；
//! 不新渲染、不 eval/脚本、不写 root（除显式 save/accept）；路径必须 root 内相对 POSIX（拒绝绝对/../盘符）；
//! 不按整篇文本硬比冒充按块对齐；对齐键重复/形态不一致 fail-closed（NF-AD-016）。

use crate::canonical::{canonical_bytes, canonical_string, digest_value, sha256_hex};
use crate::error::{CoreError, OpOutcome};
use crate::schema::validate;
use serde_json::{json, Value};
use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::{Path, PathBuf};
use std::time::{Instant, SystemTime, UNIX_EPOCH};

pub const REPORT_SCHEMA: &str = "nf-assembly-diff";
pub const REPORT_SCHEMA_ID: &str = "nf-assembly-diff/1";
pub const VERIFY_SCHEMA: &str = "nf-assembly-diff-verify";
pub const SAVE_SCHEMA: &str = "nf-assembly-diff-save";
pub const LIST_SCHEMA: &str = "nf-assembly-diff-list";
pub const SOURCE_SCHEMA: &str = "nf-assembly-diff-source";
pub const ACCEPT_SCHEMA: &str = "nf-diff-accept";
pub const ACCEPT_SCHEMA_ID: &str = "nf-diff-accept/1";
pub const ACCEPT_LIST_SCHEMA: &str = "nf-diff-acceptance-list";
pub const REPORT_DIR: &str = "assembly-diffs";
pub const ACCEPT_DIR: &str = "delivery-acceptances";
pub const POINTER_FILE: &str = "current.json";
pub const POINTER_SCHEMA_ID: &str = "nf-delivery-pointer/1";
/// Myers O(ND) 最大 D（超过则如实标 exact=false 并退化为整段 -/+，防病态输入内存/时间爆炸；仍可读可还原）
const MAX_D: usize = 2500;
const DEFAULT_CONTEXT: usize = 3;

fn fix_of(code: &str) -> String {
    crate::error::registry().get(code).map(|m| m.fix.clone()).unwrap_or_default()
}

fn err(code: &str, msg: impl Into<String>) -> CoreError {
    CoreError::new(code).with_message(msg).with_fix(fix_of(code)).at("$")
}

fn err_at(code: &str, path: &str, msg: impl Into<String>) -> CoreError {
    CoreError::new(code).with_message(msg).with_fix(fix_of(code)).at(path)
}

fn push_issue(issues: &mut Vec<Value>, code: &str, path: &str, msg: impl Into<String>, fix: &str) {
    issues.push(json!({"code": code, "path": path, "message": msg.into(), "fix": fix}));
}

fn now_iso() -> String { crate::environment::now_iso() }

fn valid_hex64(s: &str) -> bool {
    s.len() == 64 && s.bytes().all(|b| b.is_ascii_digit() || (b >= b'a' && b <= b'f'))
}

fn valid_report_id(s: &str) -> bool {
    s.len() == 19 && s.starts_with("ad_") && s[3..].bytes().all(|b| b.is_ascii_digit() || (b >= b'a' && b <= b'f'))
}

fn valid_accept_id(s: &str) -> bool {
    s.len() == 19 && s.starts_with("ac_") && s[3..].bytes().all(|b| b.is_ascii_digit() || (b >= b'a' && b <= b'f'))
}

fn read_json_file(path: &Path) -> Option<Value> {
    let bytes = fs::read(path).ok()?;
    serde_json::from_slice::<Value>(&bytes).ok()
}

fn require_root(req: &Value) -> Result<PathBuf, CoreError> {
    match req.get("root").and_then(Value::as_str) {
        Some(s) if !s.trim().is_empty() => Ok(PathBuf::from(s.replace('\\', "/"))),
        _ => Err(err_at("NF-AD-001", "$.root", "缺 root（数据根路径，非空 string）")),
    }
}

fn write_atomic(dir: &Path, path: &Path, bytes: &[u8]) -> Result<(), CoreError> {
    if let Err(e) = fs::create_dir_all(dir) {
        return Err(err_at("NF-AD-010", "$.root", format!("创建目录失败（{}）：{e}", dir.display())));
    }
    let nanos = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0);
    let tmp = dir.join(format!(".tmp-{}-{nanos}", std::process::id()));
    if let Err(e) = fs::write(&tmp, bytes) {
        let _ = fs::remove_file(&tmp);
        return Err(err_at("NF-AD-010", "$.root", format!("写临时文件失败：{e}")));
    }
    if let Err(e) = fs::rename(&tmp, path) {
        let _ = fs::remove_file(&tmp);
        return Err(err_at("NF-AD-010", "$.root", format!("落盘失败（{}）：{e}", path.display())));
    }
    Ok(())
}

// ================================================================ Myers line diff

#[derive(Debug, Clone, PartialEq)]
enum Op { Equal(String), Del(String), Ins(String) }

fn split_lines(text: &str) -> Vec<String> {
    if text.is_empty() { return Vec::new(); }
    let mut v: Vec<String> = text.split('\n').map(|l| l.strip_suffix('\r').unwrap_or(l).to_string()).collect();
    if text.ends_with('\n') { v.pop(); }
    v
}

/// Myers O(ND) 最短编辑脚本（snake 对角线 + 回溯）；超过 max_d 时返回 (None, false) 由调用方显式退化。
fn myers_core(a: &[String], b: &[String], max_d: usize) -> (Vec<Op>, bool) {
    let n = a.len() as isize;
    let m = b.len() as isize;
    if n == 0 { return (b.iter().map(|s| Op::Ins(s.clone())).collect(), true); }
    if m == 0 { return (a.iter().map(|s| Op::Del(s.clone())).collect(), true); }
    let max = (n + m) as usize;
    let cap = max_d.min(max);
    let off = max as isize;
    let mut v = vec![0isize; 2 * max + 1];
    let mut trace: Vec<Vec<isize>> = Vec::new();
    let mut final_d: Option<usize> = None;
    'outer: for d in 0..=(cap as isize) {
        // 只存 k∈[-d,d] 的快照（紧凑；避免 max*D 内存）
        let mut snap: Vec<isize> = Vec::with_capacity(2 * d as usize + 1);
        for k in -d..=d { snap.push(v[(k + off) as usize]); }
        trace.push(snap);
        let mut k = -d;
        while k <= d {
            let idx_up = (k + 1 + off) as usize;
            let idx_left = (k - 1 + off) as usize;
            let mut x = if k == -d || (k != d && v[idx_left] < v[idx_up]) { v[idx_up] } else { v[idx_left] + 1 };
            let mut y = x - k;
            while x < n && y < m && a[x as usize] == b[y as usize] { x += 1; y += 1; }
            v[(k + off) as usize] = x;
            if x >= n && y >= m { final_d = Some(d as usize); break 'outer; }
            k += 2;
        }
    }
    let Some(fd) = final_d else {
        let mut ops: Vec<Op> = a.iter().map(|s| Op::Del(s.clone())).collect();
        ops.extend(b.iter().map(|s| Op::Ins(s.clone())));
        return (ops, false);
    };
    let mut ops: Vec<Op> = Vec::new();
    let mut x = n;
    let mut y = m;
    for d in (1..=fd).rev() {
        let dd = d as isize;
        let snap = &trace[d];
        let get = |k: isize| -> isize { snap[(k + dd) as usize] };
        let k = x - y;
        let prev_k = if k == -dd || (k != dd && get(k - 1) < get(k + 1)) { k + 1 } else { k - 1 };
        let prev_x = get(prev_k);
        let prev_y = prev_x - prev_k;
        while x > prev_x && y > prev_y {
            x -= 1; y -= 1;
            ops.push(Op::Equal(a[x as usize].clone()));
        }
        if x == prev_x {
            y -= 1;
            ops.push(Op::Ins(b[y as usize].clone()));
        } else {
            x -= 1;
            ops.push(Op::Del(a[x as usize].clone()));
        }
    }
    while x > 0 && y > 0 { x -= 1; y -= 1; ops.push(Op::Equal(a[x as usize].clone())); }
    while x > 0 { x -= 1; ops.push(Op::Del(a[x as usize].clone())); }
    while y > 0 { y -= 1; ops.push(Op::Ins(b[y as usize].clone())); }
    ops.reverse();
    (ops, true)
}

/// 去公共前后缀后再 Myers；返回 (ops, exact)。
fn myers_ops(a: &[String], b: &[String]) -> (Vec<Op>, bool) {
    let mut pre = 0usize;
    while pre < a.len() && pre < b.len() && a[pre] == b[pre] { pre += 1; }
    let mut suf = 0usize;
    while suf < a.len() - pre && suf < b.len() - pre && a[a.len() - 1 - suf] == b[b.len() - 1 - suf] { suf += 1; }
    let mut ops: Vec<Op> = a[..pre].iter().map(|s| Op::Equal(s.clone())).collect();
    let (mid, exact) = myers_core(&a[pre..a.len() - suf], &b[pre..b.len() - suf], MAX_D);
    ops.extend(mid);
    ops.extend(a[a.len() - suf..].iter().map(|s| Op::Equal(s.clone())));
    (ops, exact)
}

/// 行级 diff → {algorithm,exact,context,hunks[{a_start,a_count,b_start,b_count,lines[{op,text}]}],stats}
pub(crate) fn line_diff_value(a_text: &str, b_text: &str, context: usize) -> Value {
    let a = split_lines(a_text);
    let b = split_lines(b_text);
    let (ops, exact) = myers_ops(&a, &b);
    // recs: (op char, text, a_consumed_before, b_consumed_before)
    let mut recs: Vec<(char, &str, usize, usize)> = Vec::new();
    let mut ai = 0usize; let mut bi = 0usize;
    let mut added = 0u64; let mut removed = 0u64; let mut equal = 0u64;
    for op in &ops {
        match op {
            Op::Equal(t) => { recs.push((' ', t.as_str(), ai, bi)); ai += 1; bi += 1; equal += 1; }
            Op::Del(t) => { recs.push(('-', t.as_str(), ai, bi)); ai += 1; removed += 1; }
            Op::Ins(t) => { recs.push(('+', t.as_str(), ai, bi)); bi += 1; added += 1; }
        }
    }
    let change_pos: Vec<usize> = recs.iter().enumerate().filter(|(_, r)| r.0 != ' ').map(|(i, _)| i).collect();
    let mut hunks: Vec<Value> = Vec::new();
    if !change_pos.is_empty() {
        let mut groups: Vec<(usize, usize)> = Vec::new();
        for cp in &change_pos {
            let s = cp.saturating_sub(context);
            let e = (*cp + context).min(recs.len() - 1);
            if let Some(last) = groups.last_mut() {
                if s <= last.1 + 1 { if e > last.1 { last.1 = e; } continue; }
            }
            groups.push((s, e));
        }
        for (s, e) in groups {
            let mut hlines: Vec<Value> = Vec::new();
            let mut ac = 0usize; let mut bc = 0usize;
            for r in &recs[s..=e] {
                hlines.push(json!({"op": r.0.to_string(), "text": r.1}));
                if r.0 != '+' { ac += 1; }
                if r.0 != '-' { bc += 1; }
            }
            let a_start = if ac == 0 { recs[s].2 } else { recs[s].2 + 1 };
            let b_start = if bc == 0 { recs[s].3 } else { recs[s].3 + 1 };
            hunks.push(json!({"a_start": a_start, "a_count": ac, "b_start": b_start, "b_count": bc, "lines": hlines}));
        }
    }
    json!({
        "algorithm": "myers", "exact": exact, "context": context,
        "hunks": hunks,
        "stats": {"added": added, "removed": removed, "equal": equal}
    })
}

// ================================================================ units

#[derive(Debug, Clone)]
struct Unit {
    key: String,
    kind: String,
    path: String,
    text: String,
    content_digest: String,
    fields: Value,
    source_refs: Vec<Value>,
    ordinal: usize,
}

#[derive(Debug, Clone)]
struct SectionView { key: String, units: Vec<Unit> }

#[derive(Debug, Clone)]
struct Resolved {
    kind: String,
    ref_: String,
    form: String,
    content_digest: String,
    artifact_digest: Value,
    units: Vec<Unit>,
    sections: Option<Vec<SectionView>>,
    strategy: String,
    align_key: String,
    unit_kind: String,
    source: Value,
    raw: String,
}

#[derive(Debug, Clone)]
struct Parsed {
    form: String,
    strategy: String,
    align_key: String,
    unit_kind: String,
    units: Vec<Unit>,
    sections: Option<Vec<SectionView>>,
    content_digest: String,
    raw: String,
}

fn unit_digest(text: &str, kind: &str, fields: &Value) -> String {
    digest_value(&json!({"text": text, "kind": kind, "fields": fields})).unwrap_or_default()
}

fn make_unit(key: String, kind: &str, path: String, text: String, fields: Value, source_refs: Vec<Value>, ordinal: usize) -> Unit {
    let content_digest = unit_digest(&text, kind, &fields);
    Unit { key, kind: kind.to_string(), path, text, content_digest, fields, source_refs, ordinal }
}

fn side_obj(u: &Unit) -> Value {
    json!({"text": u.text, "digest": u.content_digest, "source_refs": u.source_refs, "key": u.key, "ordinal": u.ordinal, "kind": u.kind, "fields": u.fields})
}

fn natural_key(s: &str) -> String {
    let mut out = String::new();
    let mut digits = String::new();
    for c in s.chars() {
        if c.is_ascii_digit() { digits.push(c); }
        else {
            if !digits.is_empty() { out.push_str(&format!("{:020}", digits.parse::<u128>().unwrap_or(0))); digits.clear(); }
            out.push(c.to_ascii_lowercase());
        }
    }
    if !digits.is_empty() { out.push_str(&format!("{:020}", digits.parse::<u128>().unwrap_or(0))); }
    out
}

fn combine_card_text(title: Option<&str>, body: &str) -> String {
    match title {
        Some(t) if !t.is_empty() => { if body.is_empty() { t.to_string() } else { format!("{t}\n{body}") } }
        _ => body.to_string(),
    }
}

fn norm_heading(s: &str) -> String {
    let t = s.trim().trim_end_matches('#').trim();
    t.split_whitespace().collect::<Vec<_>>().join(" ").to_lowercase()
}

fn heading_of(line: &str) -> Option<(usize, &str)> {
    let t = line.trim_start();
    let h = t.bytes().take_while(|b| *b == b'#').count();
    if h == 0 || h > 6 { return None; }
    let rest = &t[h..];
    if rest.is_empty() || rest.starts_with(' ') || rest.starts_with('\t') { Some((h, rest)) } else { None }
}

// ---------------------------------------------------------------- markdown source refs / parse

struct MdCtx<'a> {
    kind: &'a str,
    ref_: &'a str,
    file_path: &'a str,
    file_digest: &'a str,
    fragments: Option<&'a [Value]>,
    prov_path: Option<&'a str>,
}

struct MdLine<'a> { no: usize, text: &'a str, u16_start: usize, u16_end: usize }

fn md_refs(ctx: &MdCtx, u16_start: usize, u16_end: usize, l1: usize, l2: usize) -> Vec<Value> {
    let mut refs: Vec<Value> = Vec::new();
    if let Some(frags) = ctx.fragments {
        for f in frags {
            let fs = f.get("start").and_then(Value::as_u64).unwrap_or(0) as usize;
            let fe = f.get("end").and_then(Value::as_u64).unwrap_or(0) as usize;
            if fs < u16_end && fe > u16_start {
                let fid = f.get("fragment_id").and_then(Value::as_str).unwrap_or("");
                if !fid.is_empty() {
                    let mut r = json!({
                        "kind": "run_fragment", "ref": fid, "fragment_id": fid,
                        "path": ctx.prov_path.unwrap_or(""), "artifact": ctx.file_path,
                        "start": fs, "end": fe,
                        "text_digest": f.get("text_digest").cloned().unwrap_or(Value::Null),
                        "locator": format!("utf16:{fs}-{fe}"),
                    });
                    if let Some(q) = f.get("quote").and_then(Value::as_str) { r["quote"] = json!(q); }
                    refs.push(r);
                    if refs.len() >= 16 { break; }
                }
            }
        }
    }
    refs.push(json!({
        "kind": if ctx.kind == "run" { "run_output" } else { "output_file" },
        "ref": ctx.ref_, "path": ctx.file_path, "digest": ctx.file_digest,
        "locator": format!("lines:{l1}-{l2}"),
    }));
    refs
}

#[allow(clippy::too_many_arguments)]
fn md_push_block(units: &mut Vec<Unit>, sec_units: &mut Vec<Unit>, sec_key: &str, block_idx: &mut usize, lines: &[MdLine], start: usize, end: usize, ctx: &MdCtx, ord: &mut usize) {
    let text = lines[start..=end].iter().map(|l| l.text).collect::<Vec<_>>().join("\n");
    let l1 = lines[start].no;
    let l2 = lines[end].no;
    let refs = md_refs(ctx, lines[start].u16_start, lines[end].u16_end, l1, l2);
    let fields = json!({});
    let path = format!("sections/{}/blocks/{}", sec_key, block_idx);
    let u = make_unit(format!("{}/b{}", sec_key, block_idx), "block", path, text, fields, refs, *ord);
    *ord += 1;
    *block_idx += 1;
    units.push(u.clone());
    sec_units.push(u);
}

/// markdown → section（按标题文本 hash；重名加 _2）+ 块（空行分隔，连续非空非标题行为一块；标题自身为 section 单元）。
fn parse_markdown(text: &str, ctx: &MdCtx) -> (Vec<Unit>, Vec<SectionView>) {
    let mut lines: Vec<MdLine> = Vec::new();
    let mut u16c = 0usize;
    for (i, chunk) in text.split_inclusive('\n').enumerate() {
        let raw_line = chunk.strip_suffix('\n').unwrap_or(chunk);
        let line = raw_line.strip_suffix('\r').unwrap_or(raw_line);
        let n = line.encode_utf16().count();
        lines.push(MdLine { no: i + 1, text: line, u16_start: u16c, u16_end: u16c + n });
        u16c += chunk.encode_utf16().count();
    }
    let mut units: Vec<Unit> = Vec::new();
    let mut sections: Vec<SectionView> = Vec::new();
    let mut heading_counts: BTreeMap<String, usize> = BTreeMap::new();
    let mut sec_key = String::new();
    let mut sec_units: Vec<Unit> = Vec::new();
    let mut block_idx = 0usize;
    let mut block_start: Option<usize> = None;
    let mut ord = 0usize;
    let mut i = 0usize;
    while i < lines.len() {
        if let Some((level, htext)) = heading_of(lines[i].text) {
            if let Some(bs) = block_start.take() {
                if i > bs { md_push_block(&mut units, &mut sec_units, &sec_key, &mut block_idx, &lines, bs, i - 1, ctx, &mut ord); }
            }
            if !sec_units.is_empty() { sections.push(SectionView { key: sec_key.clone(), units: std::mem::take(&mut sec_units) }); }
            let norm = norm_heading(htext);
            let full = sha256_hex(norm.as_bytes());
            let hash = full[..8].to_string();
            let cnt = heading_counts.entry(hash.clone()).or_insert(0);
            *cnt += 1;
            let key = if *cnt == 1 { format!("h_{hash}") } else { format!("h_{hash}_{}", *cnt) };
            sec_key = key.clone();
            block_idx = 0;
            let htext_line = lines[i].text.trim_end().to_string();
            let fields = json!({"level": level, "heading": norm});
            let refs = md_refs(ctx, lines[i].u16_start, lines[i].u16_end, lines[i].no, lines[i].no);
            let u = make_unit(format!("{key}/heading"), "section", format!("sections/{key}/heading"), htext_line, fields, refs, ord);
            ord += 1;
            units.push(u.clone());
            sec_units.push(u);
            i += 1;
            continue;
        }
        if lines[i].text.trim().is_empty() {
            if let Some(bs) = block_start.take() { md_push_block(&mut units, &mut sec_units, &sec_key, &mut block_idx, &lines, bs, i - 1, ctx, &mut ord); }
            i += 1;
            continue;
        }
        if block_start.is_none() {
            if sec_key.is_empty() { sec_key = "preamble".to_string(); }
            block_start = Some(i);
        }
        i += 1;
    }
    if let Some(bs) = block_start.take() { md_push_block(&mut units, &mut sec_units, &sec_key, &mut block_idx, &lines, bs, lines.len() - 1, ctx, &mut ord); }
    if !sec_units.is_empty() { sections.push(SectionView { key: sec_key.clone(), units: sec_units }); }
    (units, sections)
}

// ================================================================ input parsing (preview / deck / qa / graph)

fn source_locator(kind: &str, ref_id: &str, version: Option<i64>) -> (String, String) {
    match kind {
        "point_unit" => (format!("point-units/{}/v{}.json", ref_id, version.unwrap_or(1)), "statement".to_string()),
        "computed_number" => (format!("computed-numbers/{ref_id}.json"), "result.display".to_string()),
        "quantity" => (format!("computed-numbers/{ref_id}.json#quantity"), "result.quantity".to_string()),
        _ => (format!("{ref_id}.json"), "ref".to_string()),
    }
}

fn parse_preview(doc: &Value) -> Result<Parsed, CoreError> {
    let form = doc.get("form_id").and_then(Value::as_str).unwrap_or("");
    if !["longform", "cards", "qa"].contains(&form) {
        return Err(err("NF-AD-004", format!("nf-form-preview/1 的 form_id 不支持：{form:?}（仅 longform|cards|qa）")));
    }
    let items = doc.get("items").and_then(Value::as_array).cloned().ok_or_else(|| err("NF-AD-004", "nf-form-preview/1 缺 items 数组"))?;
    let mut units: Vec<Unit> = Vec::new();
    let mut sections: Vec<SectionView> = Vec::new();
    match form {
        "longform" => {
            let mut heading_counts: BTreeMap<String, usize> = BTreeMap::new();
            let mut cur_key = String::new();
            let mut cur_units: Vec<Unit> = Vec::new();
            let mut block_idx = 0usize;
            for (i, it) in items.iter().enumerate() {
                let id = it.get("id").and_then(Value::as_str).filter(|s| !s.is_empty()).ok_or_else(|| err("NF-AD-004", format!("preview items[{i}] 缺 id（对齐键）")))?;
                let role = it.get("role").and_then(Value::as_str).unwrap_or("");
                let text = it.get("text").and_then(Value::as_str).unwrap_or("").to_string();
                let refs = it.get("source_refs").and_then(Value::as_array).cloned().unwrap_or_default();
                if role == "heading" || role == "title" {
                    if !cur_units.is_empty() { sections.push(SectionView { key: cur_key.clone(), units: std::mem::take(&mut cur_units) }); }
                    let norm = norm_heading(&text);
                    let full = sha256_hex(norm.as_bytes());
                    let hash = full[..8].to_string();
                    let cnt = heading_counts.entry(hash.clone()).or_insert(0);
                    *cnt += 1;
                    cur_key = if *cnt == 1 { format!("h_{hash}") } else { format!("h_{hash}_{}", *cnt) };
                    block_idx = 0;
                    let fields = json!({"role": role, "level": it.get("level").cloned().unwrap_or(Value::Null)});
                    let u = make_unit(id.to_string(), "section", format!("sections/{}/heading", cur_key), text, fields, refs, i);
                    units.push(u.clone());
                    cur_units.push(u);
                } else {
                    if cur_key.is_empty() { cur_key = "preamble".to_string(); }
                    let fields = json!({"role": role, "unit_id": it.get("unit_id").cloned().unwrap_or(Value::Null), "src_path": it.get("path").cloned().unwrap_or(Value::Null)});
                    let u = make_unit(id.to_string(), "block", format!("sections/{}/blocks/{}", cur_key, block_idx), text, fields, refs, i);
                    block_idx += 1;
                    units.push(u.clone());
                    cur_units.push(u);
                }
            }
            if !cur_units.is_empty() { sections.push(SectionView { key: cur_key, units: cur_units }); }
            Ok(Parsed {
                form: "longform".into(), strategy: "section_block".into(), align_key: "block_id".into(), unit_kind: "block".into(),
                units, sections: Some(sections),
                content_digest: digest_value(doc).unwrap_or_default(), raw: canonical_string(doc).unwrap_or_default(),
            })
        }
        "cards" => {
            for (i, it) in items.iter().enumerate() {
                let id = it.get("id").and_then(Value::as_str).filter(|s| !s.is_empty()).ok_or_else(|| err("NF-AD-004", format!("preview items[{i}] 缺 id（对齐键）")))?;
                let title = it.get("title").and_then(Value::as_str).map(str::to_string);
                let body = it.get("text").and_then(Value::as_str).unwrap_or("");
                let text = combine_card_text(title.as_deref(), body);
                let role = it.get("role").and_then(Value::as_str).unwrap_or("");
                let title_v = match &title { Some(t) => json!(t), None => Value::Null };
                let fields = json!({"title": title_v, "role": role});
                let refs = it.get("source_refs").and_then(Value::as_array).cloned().unwrap_or_default();
                units.push(make_unit(id.to_string(), "card", format!("cards/{id}"), text, fields, refs, i));
            }
            Ok(Parsed {
                form: "cards".into(), strategy: "card_id".into(), align_key: "card_id".into(), unit_kind: "card".into(),
                units, sections: None,
                content_digest: digest_value(doc).unwrap_or_default(), raw: canonical_string(doc).unwrap_or_default(),
            })
        }
        _ => {
            for (i, it) in items.iter().enumerate() {
                let id = it.get("id").and_then(Value::as_str).filter(|s| !s.is_empty()).ok_or_else(|| err("NF-AD-004", format!("preview items[{i}] 缺 id（对齐键）")))?;
                let question = it.get("question").and_then(Value::as_str).unwrap_or("");
                let answer = it.get("answer").and_then(Value::as_str).or_else(|| it.get("text").and_then(Value::as_str)).unwrap_or("");
                let status = it.get("status").and_then(Value::as_str).unwrap_or("candidate");
                let text = format!("Q: {question}\nA: {answer}");
                let fields = json!({"question": question, "answer": answer, "status": status});
                let refs = it.get("source_refs").and_then(Value::as_array).cloned().unwrap_or_default();
                units.push(make_unit(id.to_string(), "qa", format!("qa/{id}"), text, fields, refs, i));
            }
            Ok(Parsed {
                form: "qa".into(), strategy: "qa_id".into(), align_key: "qa_id".into(), unit_kind: "qa".into(),
                units, sections: None,
                content_digest: digest_value(doc).unwrap_or_default(), raw: canonical_string(doc).unwrap_or_default(),
            })
        }
    }
}

fn parse_deck(doc: &Value, hint: &str) -> Result<Parsed, CoreError> {
    let mut c = doc.clone();
    if let Some(o) = c.as_object_mut() { for k in ["deck_digest", "created_at", "updated_at", "by"] { o.remove(k); } }
    let computed = digest_value(&c).unwrap_or_default();
    if let Some(rec) = doc.get("deck_digest").and_then(Value::as_str) {
        if rec != computed {
            return Err(err("NF-AD-003", format!("card-deck {hint} 的 deck_digest 复算不符（记录 {rec}，复算 {computed}）；artifact 被改或不是同一次装配")));
        }
    }
    let mut cards = doc.get("cards").and_then(Value::as_array).cloned().ok_or_else(|| err("NF-AD-004", format!("card-deck {hint} 缺 cards 数组")))?;
    cards.sort_by(|a, b| {
        let ka = (a.get("ordinal").and_then(Value::as_i64).unwrap_or(0), a.get("id").and_then(Value::as_str).unwrap_or("").to_string());
        let kb = (b.get("ordinal").and_then(Value::as_i64).unwrap_or(0), b.get("id").and_then(Value::as_str).unwrap_or("").to_string());
        ka.cmp(&kb)
    });
    let mut units = Vec::new();
    for (i, card) in cards.iter().enumerate() {
        let id = card.get("id").and_then(Value::as_str).filter(|s| !s.is_empty()).ok_or_else(|| err("NF-AD-004", format!("card-deck {hint} cards[{i}] 缺 id（对齐键）")))?;
        let title = card.get("title").and_then(Value::as_str).map(str::to_string);
        let body = card.get("body").and_then(Value::as_str).unwrap_or("");
        let text = combine_card_text(title.as_deref(), body);
        let role = card.get("role").and_then(Value::as_str).unwrap_or("point");
        let title_v = match &title { Some(t) => json!(t), None => Value::Null };
        let fields = json!({"title": title_v, "role": role});
        let refs = card.get("source_refs").and_then(Value::as_array).cloned().unwrap_or_default();
        units.push(make_unit(id.to_string(), "card", format!("cards/{id}"), text, fields, refs, i));
    }
    Ok(Parsed {
        form: "cards".into(), strategy: "card_id".into(), align_key: "card_id".into(), unit_kind: "card".into(),
        units, sections: None, content_digest: computed, raw: canonical_string(doc).unwrap_or_default(),
    })
}

fn parse_qa_set(doc: &Value, hint: &str) -> Result<Parsed, CoreError> {
    let mut c = doc.clone();
    if let Some(o) = c.as_object_mut() { for k in ["set_digest", "created_at", "updated_at", "by"] { o.remove(k); } }
    let computed = digest_value(&c).unwrap_or_default();
    if let Some(rec) = doc.get("set_digest").and_then(Value::as_str) {
        if rec != computed {
            return Err(err("NF-AD-003", format!("qa-set {hint} 的 set_digest 复算不符（记录 {rec}，复算 {computed}）；artifact 被改或不是同一次装配")));
        }
    }
    let mut items = doc.get("items").and_then(Value::as_array).cloned().ok_or_else(|| err("NF-AD-004", format!("qa-set {hint} 缺 items 数组")))?;
    items.sort_by(|a, b| {
        let ka = (a.get("ordinal").and_then(Value::as_i64).unwrap_or(0), a.get("id").and_then(Value::as_str).unwrap_or("").to_string());
        let kb = (b.get("ordinal").and_then(Value::as_i64).unwrap_or(0), b.get("id").and_then(Value::as_str).unwrap_or("").to_string());
        ka.cmp(&kb)
    });
    let mut units = Vec::new();
    for (i, it) in items.iter().enumerate() {
        let id = it.get("id").and_then(Value::as_str).filter(|s| !s.is_empty()).ok_or_else(|| err("NF-AD-004", format!("qa-set {hint} items[{i}] 缺 id（对齐键）")))?;
        let question = it.get("question").and_then(Value::as_str).unwrap_or("");
        let answer = it.get("answer").and_then(Value::as_str).unwrap_or("");
        let status = it.get("status").and_then(Value::as_str).unwrap_or("candidate");
        let text = format!("Q: {question}\nA: {answer}");
        let fields = json!({"question": question, "answer": answer, "status": status});
        let refs = it.get("source_refs").and_then(Value::as_array).cloned().unwrap_or_default();
        units.push(make_unit(id.to_string(), "qa", format!("qa/{id}"), text, fields, refs, i));
    }
    Ok(Parsed {
        form: "qa".into(), strategy: "qa_id".into(), align_key: "qa_id".into(), unit_kind: "qa".into(),
        units, sections: None, content_digest: computed, raw: canonical_string(doc).unwrap_or_default(),
    })
}

fn parse_graph(doc: &Value, hint: &str) -> Result<Parsed, CoreError> {
    let mut c = doc.clone();
    if let Some(o) = c.as_object_mut() { for k in ["projection_digest", "created_at", "updated_at", "by"] { o.remove(k); } }
    let computed = digest_value(&c).unwrap_or_default();
    if let Some(rec) = doc.get("projection_digest").and_then(Value::as_str) {
        if rec != computed {
            return Err(err("NF-AD-003", format!("projection graph {hint} 的 projection_digest 复算不符（记录 {rec}，复算 {computed}）；artifact 被改或不是同一次装配")));
        }
    }
    if let Some(ids) = doc.get("delivery_form_ids").and_then(Value::as_array) {
        if !ids.is_empty() && !ids.iter().any(|x| x.as_str() == Some("longform")) {
            return Err(err("NF-AD-004", format!("projection graph {hint} 未声明 longform 形态投影（delivery_form_ids 不含 longform）")));
        }
    }
    let gid = doc.get("id").and_then(Value::as_str).unwrap_or("");
    let title = doc.get("title").and_then(Value::as_str).unwrap_or("");
    let self_ref = json!({"kind": "projection_graph", "ref": gid, "digest": computed, "path": hint});
    let sources = doc.get("sources").and_then(Value::as_array).cloned().unwrap_or_default();
    let mut pls: Vec<Value> = doc.get("placements").and_then(Value::as_array).cloned().unwrap_or_default().into_iter()
        .filter(|p| p.get("form").and_then(Value::as_str) == Some("longform")).collect();
    let unit_pos = |u: &str| -> usize { match u { "title" => 0, "lead" => 1, "body" => 2, "sources" => 3, _ => 4 } };
    pls.sort_by(|a, b| {
        let ua = a.get("unit_id").and_then(Value::as_str).unwrap_or("");
        let ub = b.get("unit_id").and_then(Value::as_str).unwrap_or("");
        (unit_pos(ua), natural_key(a.get("path").and_then(Value::as_str).unwrap_or("")), a.get("id").and_then(Value::as_str).unwrap_or("").to_string())
            .cmp(&(unit_pos(ub), natural_key(b.get("path").and_then(Value::as_str).unwrap_or("")), b.get("id").and_then(Value::as_str).unwrap_or("").to_string()))
    });
    let mut units: Vec<Unit> = Vec::new();
    let mut ord = 0usize;
    if !title.is_empty() {
        let fields = json!({"role": "title"});
        units.push(make_unit("title".to_string(), "section", "title".to_string(), title.to_string(), fields, vec![self_ref.clone()], ord));
        ord += 1;
    }
    for p in &pls {
        let pid = p.get("id").and_then(Value::as_str).filter(|s| !s.is_empty()).ok_or_else(|| err("NF-AD-004", format!("projection graph {hint} placement 缺 id（对齐键）")))?;
        let unit_id = p.get("unit_id").and_then(Value::as_str).unwrap_or("");
        let ppath = p.get("path").and_then(Value::as_str).unwrap_or("");
        let text = p.get("rendered").and_then(Value::as_str).unwrap_or("").to_string();
        let role = if unit_id == "lead" { "lead" } else if unit_id == "sources" { "source" } else if ppath.contains("heading") || unit_id.contains("heading") { "heading" } else { "paragraph" };
        let kind = if role == "heading" { "section" } else { "block" };
        let sid = p.get("source_id").and_then(Value::as_str).unwrap_or("");
        let sref = match sources.iter().find(|s| s.get("id").and_then(Value::as_str) == Some(sid)) {
            Some(s) => {
                let skind = s.get("kind").and_then(Value::as_str).unwrap_or("");
                let sref_id = s.get("ref").and_then(Value::as_str).unwrap_or("");
                let ver = p.get("source_version").and_then(Value::as_i64).or(s.get("version").and_then(Value::as_i64));
                let (sp, loc) = source_locator(skind, sref_id, ver);
                let dig = p.get("source_digest").and_then(Value::as_str).or(s.get("source_digest").and_then(Value::as_str)).unwrap_or("");
                let mut r = json!({"kind": skind, "ref": sref_id, "digest": dig, "path": sp, "source_id": sid, "locator": loc});
                if let Some(t) = s.get("title").and_then(Value::as_str) { r["title"] = json!(t); }
                if let Some(v) = ver { r["version"] = json!(v); }
                if skind == "point_unit" { r["point_id"] = json!(sref_id); }
                r
            }
            None => self_ref.clone(),
        };
        let fields = json!({"role": role, "unit_id": unit_id, "placement_path": ppath});
        units.push(make_unit(pid.to_string(), kind, format!("placements/{pid}"), text, fields, vec![sref], ord));
        ord += 1;
    }
    Ok(Parsed {
        form: "longform".into(), strategy: "section_block".into(), align_key: "block_id".into(), unit_kind: "block".into(),
        units, sections: None, content_digest: computed, raw: canonical_string(doc).unwrap_or_default(),
    })
}

fn parse_doc_units(doc: &Value, hint: &str) -> Result<Parsed, CoreError> {
    let schema = doc.get("schema").and_then(Value::as_str).unwrap_or("");
    match schema {
        "nf-form-preview/1" => parse_preview(doc),
        "nf-card-deck/1" => parse_deck(doc, hint),
        "nf-qa-set/1" => parse_qa_set(doc, hint),
        "nf-projection-graph/1" => parse_graph(doc, hint),
        _ => Err(err("NF-AD-004", format!("输入 {hint} 的 JSON schema 不支持：{schema:?}（仅 nf-form-preview/1、nf-card-deck/1、nf-qa-set/1、nf-projection-graph/1；markdown/text 走 longform）"))),
    }
}

#[allow(clippy::too_many_arguments)]
fn parse_content(bytes: &[u8], artifact_path: &str, kind: &str, ref_: &str, file_rel: &str, file_digest: &str, fragments: Option<&[Value]>, prov_path: Option<&str>, side: &str) -> Result<Parsed, CoreError> {
    let ext = artifact_path.rsplit('.').next().unwrap_or("").to_ascii_lowercase();
    let first = bytes.iter().find(|b| !b.is_ascii_whitespace());
    let is_json = ext == "json" || matches!(first, Some(b'{') | Some(b'['));
    let sp = format!("$.{side}");
    if is_json {
        let v: Value = serde_json::from_slice(bytes).map_err(|e| err_at("NF-AD-004", &sp, format!("输入 {file_rel} 不是合法 JSON：{e}")))?;
        if !v.is_object() { return Err(err_at("NF-AD-004", &sp, format!("输入 {file_rel} 的 JSON 顶层必须是 object"))); }
        return parse_doc_units(&v, file_rel);
    }
    let text = String::from_utf8_lossy(bytes).to_string();
    let ctx = MdCtx { kind, ref_, file_path: file_rel, file_digest, fragments, prov_path };
    let (units, sections) = parse_markdown(&text, &ctx);
    Ok(Parsed {
        form: "longform".into(), strategy: "section_block".into(), align_key: "section_heading+block_lcs".into(), unit_kind: "block".into(),
        units, sections: Some(sections), content_digest: file_digest.to_string(), raw: text,
    })
}

// ---------------------------------------------------------------- resolve inputs

fn check_form_req(form_req: &Option<String>, actual: &str, sp: &str, label: &str) -> Result<String, CoreError> {
    match form_req {
        Some(f) if f != actual => Err(err_at("NF-AD-004", &format!("{sp}.form"), format!("请求 form={f} 与{label}内容形态 {actual} 不一致"))),
        _ => Ok(actual.to_string()),
    }
}

fn resolve_run(root: &Path, obj: &serde_json::Map<String, Value>, sp: &str, form_req: &Option<String>, side: &str) -> Result<Resolved, CoreError> {
    let ref_raw = obj.get("ref").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty())
        .ok_or_else(|| err_at("NF-AD-001", &format!("{sp}.ref"), "kind=run 需要 ref（root 内 run 目录，如 runs/<order>/<run>）"))?;
    let run_rel = ref_raw.trim_start_matches("./").trim_end_matches('/').to_string();
    if let Err(e) = crate::fsutil::validate_rel_path(&run_rel) {
        return Err(err_at("NF-AD-002", &format!("{sp}.ref"), format!("run_dir 不安全：{ref_raw:?}（{}）；必须是 root 内相对 POSIX 路径", e.message)));
    }
    let run_dir = root.join(&run_rel);
    let rj = read_json_file(&run_dir.join("run.json")).ok_or_else(|| err_at("NF-AD-002", &format!("{sp}.ref"), format!("run.json 不存在或不是合法 JSON：{run_rel}/run.json")))?;
    if rj.get("schema").and_then(Value::as_str) != Some("nf-run/1") {
        return Err(err_at("NF-AD-004", &format!("{sp}.ref"), format!("{run_rel}/run.json 不是 nf-run/1")));
    }
    if rj.get("status").and_then(Value::as_str) != Some("completed") {
        return Err(err_at("NF-AD-004", &format!("{sp}.ref"), format!("run {run_rel} 状态不是 completed（{:?}）：未完成/未交付的 run 没有最终产物；先 order run 跑完", rj.get("status"))));
    }
    let prov_rel = format!("{run_rel}/provenance.json");
    let prov = read_json_file(&root.join(&prov_rel)).ok_or_else(|| err_at("NF-AD-004", &format!("{sp}.ref"), format!("run {run_rel} 没有 provenance.json（不是已交付 run/没有最终产物 result.md）")))?;
    let artifact = prov.get("artifact").and_then(Value::as_str).unwrap_or("result.md").to_string();
    if crate::fsutil::validate_rel_path(&artifact).is_err() {
        return Err(err_at("NF-AD-004", &format!("{sp}.ref"), format!("provenance.artifact 路径不安全：{artifact:?}")));
    }
    let artifact_rel = format!("{run_rel}/{artifact}");
    let bytes = fs::read(root.join(&artifact_rel)).map_err(|e| err_at("NF-AD-002", &format!("{sp}.ref"), format!("读不到 run 产物 {artifact_rel}：{e}")))?;
    let file_digest = sha256_hex(&bytes);
    if let Some(ad) = prov.get("artifact_digest").and_then(Value::as_str) {
        if ad != file_digest {
            return Err(err_at("NF-AD-003", &format!("{sp}.ref"), format!("run 产物 digest 不符：provenance.artifact_digest={ad}，实际 sha256={file_digest}（被改？）")));
        }
    }
    let fragments = prov.get("fragments").and_then(Value::as_array).cloned().unwrap_or_default();
    let frag_arg = if fragments.is_empty() { None } else { Some(fragments.as_slice()) };
    let parsed = parse_content(&bytes, &artifact, "run", &run_rel, &artifact_rel, &file_digest, frag_arg, Some(&prov_rel), side)?;
    let form = check_form_req(form_req, &parsed.form, sp, " run 产物")?;
    let mut source = json!({"run_dir": run_rel, "artifact": artifact_rel, "provenance": prov_rel, "artifact_digest": file_digest});
    if let Some(v) = rj.get("run_id") { source["run_id"] = v.clone(); }
    if let Some(v) = rj.pointer("/order_ref/order_id") { source["order_id"] = v.clone(); }
    Ok(Resolved {
        kind: "run".into(), ref_: run_rel, form, content_digest: parsed.content_digest,
        artifact_digest: json!(file_digest), units: parsed.units, sections: parsed.sections,
        strategy: parsed.strategy, align_key: parsed.align_key, unit_kind: parsed.unit_kind, source, raw: parsed.raw,
    })
}

fn resolve_file_or_inline(root: &Path, obj: &serde_json::Map<String, Value>, kind: &str, sp: &str, form_req: &Option<String>, side: &str) -> Result<Resolved, CoreError> {
    if kind == "assembly" {
        if let Some(doc) = obj.get("doc") {
            if !doc.is_object() { return Err(err_at("NF-AD-001", &format!("{sp}.doc"), "doc 必须是 object（内联 assembly 文档）")); }
            let parsed = parse_doc_units(doc, "inline")?;
            let form = check_form_req(form_req, &parsed.form, sp, "内联 doc")?;
            let digest = digest_value(doc).unwrap_or_default();
            let source = json!({"inline": true, "schema": doc.get("schema").cloned().unwrap_or(Value::Null)});
            return Ok(Resolved {
                kind: "assembly".into(), ref_: "inline".into(), form, content_digest: digest, artifact_digest: Value::Null,
                units: parsed.units, sections: parsed.sections, strategy: parsed.strategy, align_key: parsed.align_key,
                unit_kind: parsed.unit_kind, source, raw: parsed.raw,
            });
        }
    }
    let ref_raw = obj.get("ref").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty())
        .ok_or_else(|| err_at("NF-AD-001", &format!("{sp}.ref"), format!("kind={kind} 需要 ref（root 内相对路径{}）", if kind == "assembly" { "或 artifact id（projections/card-decks/qa-sets 下的 id）" } else { "" })))?;
    let mut rel = ref_raw.trim_start_matches("./").trim_end_matches('/').to_string();
    if let Err(e) = crate::fsutil::validate_rel_path(&rel) {
        return Err(err_at("NF-AD-002", &format!("{sp}.ref"), format!("ref 不安全：{ref_raw:?}（{}）；必须是 root 内相对 POSIX 路径，不接受绝对路径/../盘符", e.message)));
    }
    if kind == "assembly" && !root.join(&rel).is_file() && !rel.contains('/') && !rel.contains('.') {
        for dir in ["projections", "card-decks", "qa-sets"] {
            let cand = format!("{dir}/{rel}.json");
            if root.join(&cand).is_file() { rel = cand; break; }
        }
    }
    let full = root.join(&rel);
    let bytes = fs::read(&full).map_err(|e| err_at("NF-AD-002", &format!("{sp}.ref"), format!("读不到输入 {rel}：{e}")))?;
    let file_digest = sha256_hex(&bytes);
    let parsed = parse_content(&bytes, &rel, kind, &rel, &rel, &file_digest, None, None, side)?;
    let form = check_form_req(form_req, &parsed.form, sp, format!("输入 {rel} ").as_str())?;
    let source = json!({"path": rel});
    Ok(Resolved {
        kind: kind.to_string(), ref_: rel, form, content_digest: parsed.content_digest,
        artifact_digest: json!(file_digest), units: parsed.units, sections: parsed.sections,
        strategy: parsed.strategy, align_key: parsed.align_key, unit_kind: parsed.unit_kind, source, raw: parsed.raw,
    })
}

fn resolve_input(root: &Path, input: &Value, side: &str) -> Result<Resolved, CoreError> {
    let sp = format!("$.{side}");
    let obj = input.as_object().ok_or_else(|| err_at("NF-AD-001", &sp, "from/to 必须是 object：{kind:run|output|assembly, ref, form?, digest?}（assembly 可给 doc 内联）"))?;
    let kind = obj.get("kind").and_then(Value::as_str).ok_or_else(|| err_at("NF-AD-001", &format!("{sp}.kind"), "缺 kind（run|output|assembly）"))?;
    if !["run", "output", "assembly"].contains(&kind) {
        return Err(err_at("NF-AD-001", &format!("{sp}.kind"), format!("kind 不支持：{kind:?}（仅 run|output|assembly）")));
    }
    let form_req = match obj.get("form").and_then(Value::as_str) {
        Some(f) if !f.is_empty() => {
            if !["longform", "cards", "qa"].contains(&f) { return Err(err_at("NF-AD-001", &format!("{sp}.form"), format!("form 不支持：{f:?}（仅 longform|cards|qa）"))); }
            Some(f.to_string())
        }
        _ => None,
    };
    let want_digest = obj.get("digest").and_then(Value::as_str).filter(|s| !s.is_empty()).map(str::to_string);
    let resolved = if kind == "run" { resolve_run(root, obj, &sp, &form_req, side)? } else { resolve_file_or_inline(root, obj, kind, &sp, &form_req, side)? };
    if let Some(w) = &want_digest {
        if w != &resolved.content_digest {
            return Err(err_at("NF-AD-003", &format!("{sp}.digest"), format!("输入 digest 不符（请求 {w}，实际 {}）；被改或不是同一输入", resolved.content_digest)));
        }
    }
    Ok(resolved)
}

// ================================================================ diff engine

fn change_id(kind: &str, path: &str, state: &str, before_digest: Option<&str>, after_digest: Option<&str>) -> String {
    let d = digest_value(&json!({"kind": kind, "path": path, "state": state, "before": before_digest, "after": after_digest})).unwrap_or_default();
    format!("chg_{}", &d[..16.min(d.len())])
}

fn make_change(kind: &str, path: &str, state: &str, before: Option<&Unit>, after: Option<&Unit>, context: usize) -> Value {
    let before_side = before.map(side_obj).unwrap_or(Value::Null);
    let after_side = after.map(side_obj).unwrap_or(Value::Null);
    let a_text = before.map(|u| u.text.as_str()).unwrap_or("");
    let b_text = after.map(|u| u.text.as_str()).unwrap_or("");
    let ld = line_diff_value(a_text, b_text, context);
    let bd = before.map(|u| u.content_digest.as_str());
    let ad = after.map(|u| u.content_digest.as_str());
    let id = change_id(kind, path, state, bd, ad);
    json!({"id": id, "kind": kind, "path": path, "state": state, "before": before_side, "after": after_side, "line_diff": ld})
}

fn keyed_diff(from: &Resolved, to: &Resolved, context: usize, changes: &mut Vec<Value>) -> Result<(), CoreError> {
    let mut from_map: BTreeMap<&str, usize> = BTreeMap::new();
    for (i, u) in from.units.iter().enumerate() {
        if from_map.insert(u.key.as_str(), i).is_some() {
            return Err(err("NF-AD-004", format!("from 输入重复对齐键：key={}（path={}）；按 id 对齐要求 key 唯一，不能按数组下标硬配", u.key, u.path)));
        }
    }
    let mut to_map: BTreeMap<&str, usize> = BTreeMap::new();
    for (i, u) in to.units.iter().enumerate() {
        if to_map.insert(u.key.as_str(), i).is_some() {
            return Err(err("NF-AD-004", format!("to 输入重复对齐键：key={}（path={}）；按 id 对齐要求 key 唯一", u.key, u.path)));
        }
    }
    for u in &from.units {
        match to_map.get(u.key.as_str()) {
            Some(&j) => {
                let v = &to.units[j];
                if u.content_digest != v.content_digest {
                    changes.push(make_change(&u.kind, &u.path, "changed", Some(u), Some(v), context));
                }
            }
            None => changes.push(make_change(&u.kind, &u.path, "removed", Some(u), None, context)),
        }
    }
    for v in &to.units {
        if !from_map.contains_key(v.key.as_str()) {
            changes.push(make_change(&v.kind, &v.path, "added", None, Some(v), context));
        }
    }
    Ok(())
}

fn flush_gap(ab: &[&Unit], bb: &[&Unit], del: &[usize], ins: &[usize], context: usize, changes: &mut Vec<Value>) {
    let paired = del.len().min(ins.len());
    for k in 0..paired {
        let a = ab[del[k]];
        let b = bb[ins[k]];
        changes.push(make_change(&a.kind, &a.path, "changed", Some(a), Some(b), context));
    }
    for k in paired..del.len() {
        let a = ab[del[k]];
        changes.push(make_change(&a.kind, &a.path, "removed", Some(a), None, context));
    }
    for k in paired..ins.len() {
        let b = bb[ins[k]];
        changes.push(make_change(&b.kind, &b.path, "added", None, Some(b), context));
    }
}

fn md_diff(from: &Resolved, to: &Resolved, context: usize, changes: &mut Vec<Value>) {
    let empty: Vec<SectionView> = Vec::new();
    let fs: &Vec<SectionView> = from.sections.as_ref().unwrap_or(&empty);
    let ts: &Vec<SectionView> = to.sections.as_ref().unwrap_or(&empty);
    let mut f_map: BTreeMap<&str, &SectionView> = BTreeMap::new();
    for s in fs { f_map.insert(s.key.as_str(), s); }
    let mut t_map: BTreeMap<&str, &SectionView> = BTreeMap::new();
    for s in ts { t_map.insert(s.key.as_str(), s); }
    let mut order: Vec<String> = Vec::new();
    for s in ts { order.push(s.key.clone()); }
    for s in fs { if !t_map.contains_key(s.key.as_str()) { order.push(s.key.clone()); } }
    for key in order {
        match (f_map.get(key.as_str()), t_map.get(key.as_str())) {
            (Some(a), Some(b)) => {
                let ah = a.units.iter().find(|u| u.kind == "section");
                let bh = b.units.iter().find(|u| u.kind == "section");
                match (ah, bh) {
                    (Some(x), Some(y)) => { if x.content_digest != y.content_digest { changes.push(make_change("section", &x.path, "changed", Some(x), Some(y), context)); } }
                    (Some(x), None) => changes.push(make_change("section", &x.path, "removed", Some(x), None, context)),
                    (None, Some(y)) => changes.push(make_change("section", &y.path, "added", None, Some(y), context)),
                    _ => {}
                }
                let ab: Vec<&Unit> = a.units.iter().filter(|u| u.kind != "section").collect();
                let bb: Vec<&Unit> = b.units.iter().filter(|u| u.kind != "section").collect();
                let ta: Vec<String> = ab.iter().map(|u| u.content_digest.clone()).collect();
                let tb: Vec<String> = bb.iter().map(|u| u.content_digest.clone()).collect();
                if ta == tb { continue; }
                let (ops, _exact) = myers_ops(&ta, &tb);
                let mut i = 0usize;
                let mut j = 0usize;
                let mut del: Vec<usize> = Vec::new();
                let mut ins: Vec<usize> = Vec::new();
                for op in &ops {
                    match op {
                        Op::Equal(_) => {
                            if !del.is_empty() || !ins.is_empty() {
                                flush_gap(&ab, &bb, &del, &ins, context, changes);
                                del.clear();
                                ins.clear();
                            }
                            i += 1;
                            j += 1;
                        }
                        Op::Del(_) => { del.push(i); i += 1; }
                        Op::Ins(_) => { ins.push(j); j += 1; }
                    }
                }
                if !del.is_empty() || !ins.is_empty() { flush_gap(&ab, &bb, &del, &ins, context, changes); }
            }
            (Some(a), None) => { for u in &a.units { changes.push(make_change(&u.kind, &u.path, "removed", Some(u), None, context)); } }
            (None, Some(b)) => { for u in &b.units { changes.push(make_change(&u.kind, &u.path, "added", None, Some(u), context)); } }
            _ => {}
        }
    }
}

fn build_changes(from: &Resolved, to: &Resolved, context: usize) -> Result<Vec<Value>, CoreError> {
    let mut changes: Vec<Value> = Vec::new();
    if from.align_key == "section_heading+block_lcs" {
        md_diff(from, to, context, &mut changes);
    } else {
        keyed_diff(from, to, context, &mut changes)?;
    }
    if changes.is_empty() && from.content_digest != to.content_digest {
        // 原始内容摘要不同但语义单元一致（例如仅文件尾空白/文档级元数据变化）：不得冒充 identical，显式给出 assembly 级 changed + 行级差异
        let fields = json!({});
        let mk_ref = |r: &Resolved| -> Value {
            let fp = r.source.get("artifact").or_else(|| r.source.get("path")).and_then(Value::as_str).unwrap_or("");
            let fd = r.artifact_digest.as_str().filter(|s| !s.is_empty()).unwrap_or(r.content_digest.as_str());
            let mut v = json!({"kind": "input", "ref": r.ref_, "digest": fd});
            if !fp.is_empty() { v["path"] = json!(fp); }
            v
        };
        let bu = make_unit("assembly".to_string(), "assembly", "$".to_string(), from.raw.clone(), fields.clone(), vec![mk_ref(from)], 0);
        let au = make_unit("assembly".to_string(), "assembly", "$".to_string(), to.raw.clone(), fields, vec![mk_ref(to)], 0);
        changes.push(make_change("assembly", "$", "changed", Some(&bu), Some(&au), context));
    }
    Ok(changes)
}

fn summary_from_changes(changes: &[Value], inputs: &Value) -> Value {
    let mut changed = 0u64;
    let mut added = 0u64;
    let mut removed = 0u64;
    let mut kinds: BTreeMap<&str, u64> = BTreeMap::new();
    for k in ["section", "block", "card", "qa", "assembly"] { kinds.insert(k, 0); }
    let mut la = 0u64;
    let mut lr = 0u64;
    let mut le = 0u64;
    for c in changes {
        match c.get("state").and_then(Value::as_str).unwrap_or("") {
            "changed" => changed += 1,
            "added" => added += 1,
            "removed" => removed += 1,
            _ => {}
        }
        let k = c.get("kind").and_then(Value::as_str).unwrap_or("");
        if let Some(v) = kinds.get_mut(k) { *v += 1; }
        if let Some(s) = c.pointer("/line_diff/stats") {
            la += s.get("added").and_then(Value::as_u64).unwrap_or(0);
            lr += s.get("removed").and_then(Value::as_u64).unwrap_or(0);
            le += s.get("equal").and_then(Value::as_u64).unwrap_or(0);
        }
    }
    let from_digest = inputs.pointer("/from/digest").and_then(Value::as_str).unwrap_or("");
    let to_digest = inputs.pointer("/to/digest").and_then(Value::as_str).unwrap_or("");
    let identical = changes.is_empty() && from_digest == to_digest;
    let units_from = inputs.pointer("/from/units").and_then(Value::as_u64).unwrap_or(0);
    let units_to = inputs.pointer("/to/units").and_then(Value::as_u64).unwrap_or(0);
    let first_change = changes.first().and_then(|c| c.get("path")).cloned().unwrap_or(Value::Null);
    json!({
        "changed": changed, "added": added, "removed": removed, "identical": identical,
        "total_changes": changes.len(), "units_from": units_from, "units_to": units_to,
        "first_change": first_change,
        "line_stats": {"added": la, "removed": lr, "equal": le},
        "changed_kinds": {
            "section": kinds.get("section").copied().unwrap_or(0), "block": kinds.get("block").copied().unwrap_or(0),
            "card": kinds.get("card").copied().unwrap_or(0), "qa": kinds.get("qa").copied().unwrap_or(0),
            "assembly": kinds.get("assembly").copied().unwrap_or(0)
        },
    })
}

fn input_obj(r: &Resolved) -> Value {
    json!({"kind": r.kind, "ref": r.ref_, "digest": r.content_digest, "form": r.form, "units": r.units.len(), "artifact_digest": r.artifact_digest, "source": r.source})
}

// ================================================================ report building / integrity / verify

pub fn report_core_digest(report: &Value) -> String {
    let mut body = report.clone();
    if let Some(o) = body.as_object_mut() {
        for k in ["report_digest", "id", "created_at", "metrics"] { o.remove(k); }
    }
    digest_value(&body).unwrap_or_default()
}

fn build_report(req: &Value) -> Result<Value, CoreError> {
    let started = Instant::now();
    if !req.is_object() { return Err(err_at("NF-AD-001", "$", "diff-build 请求必须是 JSON object")); }
    let root = require_root(req)?;
    let from_v = req.get("from").ok_or_else(|| err_at("NF-AD-001", "$.from", "缺 from（{kind,ref,...} 输入）"))?;
    let to_v = req.get("to").ok_or_else(|| err_at("NF-AD-001", "$.to", "缺 to（{kind,ref,...} 输入）"))?;
    let context = match req.get("context") {
        None | Some(Value::Null) => DEFAULT_CONTEXT,
        Some(v) => match v.as_u64() {
            Some(n) if n <= 10 => n as usize,
            _ => return Err(err_at("NF-AD-001", "$.context", "context 必须是 0..=10 的整数（行级 diff 上下文行数）")),
        },
    };
    let at = match req.get("at") {
        None | Some(Value::Null) => now_iso(),
        Some(Value::String(s)) if !s.is_empty() => s.clone(),
        _ => return Err(err_at("NF-AD-001", "$.at", "at 必须是非空 ISO8601 string")),
    };
    let from = resolve_input(&root, from_v, "from")?;
    let to = resolve_input(&root, to_v, "to")?;
    if from.form != to.form || from.strategy != to.strategy || from.align_key != to.align_key || from.unit_kind != to.unit_kind {
        return Err(err("NF-AD-016", format!(
            "from 与 to 不能按同一对齐键比较：from(form={}, strategy={}, key={}) vs to(form={}, strategy={}, key={})；两边请用同一形态/同一对齐方式（md↔md、preview↔preview/graph、deck↔deck、qa-set↔qa-set）",
            from.form, from.strategy, from.align_key, to.form, to.strategy, to.align_key
        )));
    }
    let inputs = json!({"from": input_obj(&from), "to": input_obj(&to)});
    let changes = build_changes(&from, &to, context)?;
    let summary = summary_from_changes(&changes, &inputs);
    let note = match from.align_key.as_str() {
        "card_id" => "按 card id 对齐（ordinal 只定序；缺/多 id → removed/added）",
        "qa_id" => "按 qa id 对齐（ordinal 只定序；status 变化也算 changed）",
        "block_id" => "按 preview item id / projection placement id 对齐（结构化 block）",
        _ => "markdown 先按标题文本 hash 归 section，再在 section 内对块做 Myers 对齐：等块锚定，间隙内 removed/added 同位数配对为 changed，余下为 added/removed",
    };
    let align = json!({"strategy": from.strategy, "key": from.align_key, "unit_kind": from.unit_kind, "note": note});
    let mut report = json!({
        "schema": REPORT_SCHEMA_ID, "id": "", "created_at": at,
        "inputs": inputs, "align": align, "changes": changes, "summary": summary,
        "metrics": {"elapsed_ms": started.elapsed().as_millis() as u64},
    });
    let body = report_core_digest(&report);
    report["report_digest"] = json!(body);
    report["id"] = json!(format!("ad_{}", &body[..16.min(body.len())]));
    if let Some(i) = validate(REPORT_SCHEMA, &report).into_iter().next() {
        return Err(err("NF-AD-005", format!("nf-assembly-diff/1 自检失败：{}（path={}）", i.message, i.path)));
    }
    Ok(report)
}

/// 报告自洽性：schema + report_digest/id 复算 + summary 复算 + 每个 change 的 id / before-after digest / line_diff 复算。
pub fn report_integrity_issues(report: &Value) -> Vec<Value> {
    let mut issues: Vec<Value> = Vec::new();
    for i in validate(REPORT_SCHEMA, report) {
        push_issue(&mut issues, "schema_invalid", &i.path, i.message, "按 app/schema/nf-assembly-diff.schema.json 修复/重跑 nf diff build");
    }
    let computed = report_core_digest(report);
    let recorded = report.get("report_digest").and_then(Value::as_str).unwrap_or("");
    if recorded != computed {
        push_issue(&mut issues, "report_digest_mismatch", "$.report_digest",
            format!("report_digest 与内容复算不一致（被改或未重算）：记录 {recorded}，复算 {computed}"),
            "不得手改报告；用 nf diff verify 复核，或重新 nf diff build 得到真实报告");
    }
    let expected_id = format!("ad_{}", &computed[..computed.len().min(16)]);
    let rid = report.get("id").and_then(Value::as_str).unwrap_or("");
    if rid != expected_id {
        push_issue(&mut issues, "report_id_mismatch", "$.id",
            format!("report.id 与 report_digest 派生的不一致：记录 {rid}，复算 {expected_id}"),
            "id = ad_ + report_digest 前 16 位；不得手改");
    }
    if let Some(changes) = report.get("changes").and_then(Value::as_array) {
        if let Some(inputs) = report.get("inputs") {
            let want = summary_from_changes(changes, inputs);
            if let Some(got) = report.get("summary").and_then(Value::as_object) {
                for k in ["changed", "added", "removed", "identical", "total_changes", "units_from", "units_to", "first_change", "line_stats", "changed_kinds"] {
                    if got.get(k) != want.get(k) {
                        push_issue(&mut issues, "summary_mismatch", &format!("$.summary.{k}"),
                            format!("summary.{k} 与 changes 复算不一致：记录 {:?}，复算 {:?}", got.get(k), want.get(k)),
                            "summary 必须由 changes 复算；不得手改报告");
                    }
                }
            } else {
                push_issue(&mut issues, "summary_missing", "$.summary", "报告缺 summary", "重新生成完整 nf-assembly-diff/1");
            }
        }
        for (idx, ch) in changes.iter().enumerate() {
            let state = ch.get("state").and_then(Value::as_str).unwrap_or("");
            let before = ch.get("before");
            let after = ch.get("after");
            let has_before = before.map(|v| v.is_object()).unwrap_or(false);
            let has_after = after.map(|v| v.is_object()).unwrap_or(false);
            let state_ok = match state {
                "added" => !has_before && has_after,
                "removed" => has_before && !has_after,
                "changed" => has_before && has_after,
                _ => false,
            };
            if !state_ok {
                push_issue(&mut issues, "state_side_mismatch", &format!("$.changes[{idx}].state"),
                    format!("state={state} 与 before/after 不匹配（added 必须 before=null 且 after 对象；removed 反之；changed 两边都要有）"),
                    "按 state 语义修报告或重新 build");
            }
            for (side, uv) in [("before", before), ("after", after)] {
                if let Some(u) = uv.filter(|v| v.is_object()) {
                    let text = u.get("text").and_then(Value::as_str).unwrap_or("");
                    let kind = u.get("kind").and_then(Value::as_str).unwrap_or("");
                    let fields = u.get("fields").cloned().unwrap_or_else(|| json!({}));
                    let d = unit_digest(text, kind, &fields);
                    if u.get("digest").and_then(Value::as_str) != Some(d.as_str()) {
                        push_issue(&mut issues, "unit_digest_mismatch", &format!("$.changes[{idx}].{side}.digest"),
                            format!("{side}.digest 与 text/kind/fields 复算不一致（记录 {:?}，复算 {d}）", u.get("digest")),
                            "不得手改 before/after；重新 build");
                    }
                }
            }
            let kind = ch.get("kind").and_then(Value::as_str).unwrap_or("");
            let cpath = ch.get("path").and_then(Value::as_str).unwrap_or("");
            let bd = before.and_then(|v| v.get("digest")).and_then(Value::as_str);
            let ad = after.and_then(|v| v.get("digest")).and_then(Value::as_str);
            let expect_cid = change_id(kind, cpath, state, bd, ad);
            if ch.get("id").and_then(Value::as_str) != Some(expect_cid.as_str()) {
                push_issue(&mut issues, "change_id_mismatch", &format!("$.changes[{idx}].id"),
                    format!("change.id 与内容派生的不一致：记录 {:?}，复算 {expect_cid}", ch.get("id")),
                    "不得手改 changes[].id；重新 build");
            }
            let a_text = before.and_then(|v| v.get("text")).and_then(Value::as_str).unwrap_or("");
            let b_text = after.and_then(|v| v.get("text")).and_then(Value::as_str).unwrap_or("");
            let ctx = ch.pointer("/line_diff/context").and_then(Value::as_u64).map(|v| v as usize).unwrap_or(DEFAULT_CONTEXT).min(10);
            let expect_ld = line_diff_value(a_text, b_text, ctx);
            if ch.get("line_diff") != Some(&expect_ld) {
                push_issue(&mut issues, "line_diff_mismatch", &format!("$.changes[{idx}].line_diff"),
                    "line_diff 与 before/after 文本的 Myers 复算不一致（被改或未按 Myers 生成）",
                    "不得手改 line_diff；重新 build");
            }
        }
    } else {
        push_issue(&mut issues, "changes_missing", "$.changes", "报告缺 changes 数组", "重新生成完整 nf-assembly-diff/1");
    }
    issues
}

/// 重新解析报告里 from/to 的输入（只对 ref-based 输入；内联 doc 视为自洽、无外部可变源）。返回 (逐侧核对, 是否全部当前)。
fn inputs_current(report: &Value, root: &Path) -> (Vec<Value>, bool) {
    let mut checked: Vec<Value> = Vec::new();
    let mut all = true;
    for side in ["from", "to"] {
        let inp = report.pointer(&format!("/inputs/{side}")).cloned().unwrap_or(Value::Null);
        let recorded = inp.get("digest").and_then(Value::as_str).unwrap_or("").to_string();
        let ref_ = inp.get("ref").and_then(Value::as_str).unwrap_or("").to_string();
        let inline = inp.pointer("/source/inline").and_then(Value::as_bool).unwrap_or(false) || ref_ == "inline";
        if inline {
            checked.push(json!({"side": side, "resolved": true, "recorded": recorded, "current": recorded, "match": true, "error": Value::Null}));
            continue;
        }
        let desc = json!({"kind": inp.get("kind").cloned().unwrap_or(Value::Null), "ref": ref_, "form": inp.get("form").cloned().unwrap_or(Value::Null)});
        match resolve_input(root, &desc, side) {
            Ok(r) => {
                let m = r.content_digest == recorded && Some(r.form.as_str()) == inp.get("form").and_then(Value::as_str);
                if !m { all = false; }
                checked.push(json!({"side": side, "resolved": true, "recorded": recorded, "current": r.content_digest, "match": m, "error": Value::Null}));
            }
            Err(e) => {
                all = false;
                checked.push(json!({"side": side, "resolved": false, "recorded": recorded, "current": Value::Null, "match": false, "error": e.code}));
            }
        }
    }
    (checked, all)
}

fn verify_report_doc(report: &Value, root: Option<&Path>) -> Value {
    let issues = report_integrity_issues(report);
    let recomputed = report_core_digest(report);
    let recorded = report.get("report_digest").and_then(Value::as_str).unwrap_or("").to_string();
    let rid = report.get("id").and_then(Value::as_str).unwrap_or("").to_string();
    let computed_id = format!("ad_{}", &recomputed[..recomputed.len().min(16)]);
    let (inputs_checked, current, stale) = match root {
        Some(r) => {
            let (checked, all) = inputs_current(report, r);
            (checked, json!(all), json!(!all))
        }
        None => (Vec::new(), Value::Null, Value::Null),
    };
    let valid = issues.is_empty();
    let mut out = json!({
        "schema": "nf-assembly-diff-verify/1", "ok": valid, "valid": valid,
        "report_id": rid, "report_digest": recorded, "recomputed_digest": recomputed, "computed_id": computed_id,
        "current": current, "stale": stale, "inputs_checked": inputs_checked, "issues": issues,
    });
    let vd = digest_value(&out).unwrap_or_default();
    out["verify_digest"] = json!(vd);
    out
}

// ================================================================ report target / ops: build/show/verify/list/save

fn resolve_report_req(req: &Value, root: Option<&Path>) -> Result<Value, CoreError> {
    if let Some(v) = req.get("report") {
        if !v.is_object() { return Err(err_at("NF-AD-001", "$.report", "report 必须是 JSON object")); }
        return Ok(v.clone());
    }
    if let Some(Value::String(p)) = req.get("report_path").or_else(|| req.get("path")) {
        if p.is_empty() { return Err(err_at("NF-AD-001", "$.report_path", "report_path 不能为空")); }
        let bytes = fs::read(p).map_err(|e| err_at("NF-AD-006", "$.report_path", format!("报告不存在或不可读：{p}（{e}）")))?;
        let v: Value = serde_json::from_slice(&bytes).map_err(|e| err_at("NF-AD-006", "$.report_path", format!("报告文件不是合法 JSON：{p}（{e}）")))?;
        if !v.is_object() { return Err(err_at("NF-AD-006", "$.report_path", "报告必须是 JSON object")); }
        return Ok(v);
    }
    if let Some(Value::String(id)) = req.get("id") {
        if !valid_report_id(id) { return Err(err_at("NF-AD-001", "$.id", format!("report id 非法：{id:?}（应为 ad_+16位小写hex）"))); }
        let r = root.ok_or_else(|| err_at("NF-AD-001", "$.root", "用 report id 需要 root（或改给报告文件路径/-）"))?;
        let p = r.join(REPORT_DIR).join(format!("{id}.json"));
        let bytes = fs::read(&p).map_err(|e| err_at("NF-AD-006", "$.id", format!("报告不存在或不可读：{id}（{}；{e}）", p.display())))?;
        let v: Value = serde_json::from_slice(&bytes).map_err(|e| err_at("NF-AD-006", "$.id", format!("报告文件不是合法 JSON：{id}（{e}）")))?;
        if !v.is_object() { return Err(err_at("NF-AD-006", "$.id", "报告必须是 JSON object")); }
        return Ok(v);
    }
    Err(err_at("NF-AD-001", "$.report", "缺 report / report_path / path / id"))
}

pub fn diff_build_op(req: &Value) -> OpOutcome {
    let report = build_report(req)?;
    Ok((0, report))
}

pub fn diff_show_op(req: &Value) -> OpOutcome {
    let root_s = req.get("root").and_then(Value::as_str).filter(|s| !s.trim().is_empty()).map(|s| PathBuf::from(s.replace('\\', "/")));
    let report = resolve_report_req(req, root_s.as_deref())?;
    let issues = report_integrity_issues(&report);
    if !issues.is_empty() {
        let f = &issues[0];
        return Err(err_at("NF-AD-005", f.get("path").and_then(Value::as_str).unwrap_or("$"),
            format!("diff 报告校验失败（{} 个 issue）：[{}] {}；被改/不自洽的报告不得冒充有效", issues.len(),
                f.get("code").and_then(Value::as_str).unwrap_or(""), f.get("message").and_then(Value::as_str).unwrap_or(""))));
    }
    Ok((0, report))
}

pub fn diff_verify_op(req: &Value) -> OpOutcome {
    let root_s = req.get("root").and_then(Value::as_str).filter(|s| !s.trim().is_empty()).map(|s| PathBuf::from(s.replace('\\', "/")));
    let report = resolve_report_req(req, root_s.as_deref())?;
    let out = verify_report_doc(&report, root_s.as_deref());
    if let Some(i) = validate(VERIFY_SCHEMA, &out).into_iter().next() {
        return Err(err("NF-AD-005", format!("nf-assembly-diff-verify/1 自检失败：{}（path={}）", i.message, i.path)));
    }
    Ok((0, out))
}

pub fn diff_list_op(req: &Value) -> OpOutcome {
    let root = require_root(req)?;
    let dir = root.join(REPORT_DIR);
    let mut rows: Vec<Value> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    if dir.is_dir() {
        let mut paths: Vec<PathBuf> = fs::read_dir(&dir).ok().into_iter().flatten().flatten().map(|e| e.path())
            .filter(|p| p.extension().and_then(|x| x.to_str()) == Some("json")).collect();
        paths.sort();
        for p in paths {
            let rel = format!("{REPORT_DIR}/{}", p.file_name().and_then(|x| x.to_str()).unwrap_or("?"));
            let stem = p.file_stem().and_then(|x| x.to_str()).unwrap_or("").to_string();
            let report = match read_json_file(&p) {
                Some(v) if v.is_object() => v,
                _ => { invalid.push(json!({"path": rel, "code": "bad_json", "message": "报告文件不可读或不是 JSON object"})); continue; }
            };
            let issues = report_integrity_issues(&report);
            let name_ok = valid_report_id(&stem);
            if !name_ok { invalid.push(json!({"path": rel, "code": "bad_report_id", "message": format!("报告文件名不是合法 report id：{stem}")})); }
            let inp = |side: &str| -> Value {
                let v = report.pointer(&format!("/inputs/{side}")).cloned().unwrap_or(Value::Null);
                json!({"kind": v.get("kind").cloned().unwrap_or(Value::Null), "ref": v.get("ref").cloned().unwrap_or(Value::Null), "digest": v.get("digest").cloned().unwrap_or(Value::Null), "form": v.get("form").cloned().unwrap_or(Value::Null)})
            };
            let sm = report.get("summary").cloned().unwrap_or_else(|| json!({}));
            rows.push(json!({
                "id": report.get("id").cloned().unwrap_or(Value::Null), "path": rel,
                "valid": issues.is_empty() && name_ok, "issues_count": issues.len(),
                "from": inp("from"), "to": inp("to"),
                "summary": { "changed": sm.get("changed").cloned().unwrap_or(json!(0)), "added": sm.get("added").cloned().unwrap_or(json!(0)), "removed": sm.get("removed").cloned().unwrap_or(json!(0)), "identical": sm.get("identical").cloned().unwrap_or(json!(false)) },
                "report_digest": report.get("report_digest").cloned().unwrap_or(Value::Null),
                "created_at": report.get("created_at").cloned().unwrap_or(Value::Null),
            }));
        }
    }
    rows.sort_by(|a, b| a["id"].as_str().unwrap_or("").cmp(b["id"].as_str().unwrap_or("")));
    let out = json!({"schema": "nf-assembly-diff-list/1", "root": root.to_string_lossy().replace('\\', "/"), "count": rows.len(), "reports": rows, "invalid": invalid});
    if let Some(i) = validate(LIST_SCHEMA, &out).into_iter().next() {
        return Err(err("NF-AD-005", format!("nf-assembly-diff-list/1 自检失败：{}（path={}）", i.message, i.path)));
    }
    Ok((0, out))
}

pub fn diff_save_op(req: &Value) -> OpOutcome {
    let root = require_root(req)?;
    let report = match req.get("report").filter(|v| v.is_object()) {
        Some(v) => v.clone(),
        None => return Err(err_at("NF-AD-001", "$.report", "缺 report（nf-assembly-diff/1 对象）")),
    };
    if !matches!(req.get("confirm"), Some(Value::Bool(true))) {
        return Err(err_at("NF-AD-007", "$.confirm", "保存 diff 报告被拒绝：缺少显式 confirm=true（CLI --confirm；MCP 还需 params._meta.consent=true + edit grant）"));
    }
    let reason = match req.get("reason").and_then(Value::as_str) {
        Some(s) if !s.trim().is_empty() => s.trim().to_string(),
        _ => return Err(err_at("NF-AD-008", "$.reason", "保存 diff 报告被拒绝：--reason 为空")),
    };
    let issues = report_integrity_issues(&report);
    if !issues.is_empty() {
        let f = &issues[0];
        return Err(err_at("NF-AD-005", f.get("path").and_then(Value::as_str).unwrap_or("$"),
            format!("保存 diff 报告被拒绝：报告校验失败（{} 个 issue）：[{}] {}（零写）", issues.len(),
                f.get("code").and_then(Value::as_str).unwrap_or(""), f.get("message").and_then(Value::as_str).unwrap_or(""))));
    }
    let id = report.get("id").and_then(Value::as_str).unwrap_or("").to_string();
    if !valid_report_id(&id) { return Err(err_at("NF-AD-001", "$.report.id", format!("report.id 非法：{id:?}（ad_+16位小写hex）"))); }
    let digest = report.get("report_digest").and_then(Value::as_str).unwrap_or("").to_string();
    let at = req.get("at").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty()).map(str::to_string).unwrap_or_else(now_iso);
    let by = req.get("by").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty()).unwrap_or("user").to_string();
    let dir = root.join(REPORT_DIR);
    let path = dir.join(format!("{id}.json"));
    let rel = format!("{REPORT_DIR}/{id}.json");
    let make_receipt = |already: bool| -> Result<Value, CoreError> {
        let doc = json!({
            "schema": "nf-assembly-diff-save/1", "saved": true, "already": already,
            "report_id": id, "report_digest": digest,
            "summary": report.get("summary").cloned().unwrap_or(Value::Null),
            "path": rel, "at": at, "by": by, "reason": reason, "confirm": true, "report": report,
        });
        if let Some(i) = validate(SAVE_SCHEMA, &doc).into_iter().next() {
            return Err(err("NF-AD-005", format!("nf-assembly-diff-save/1 自检失败：{}（path={}）", i.message, i.path)));
        }
        Ok(doc)
    };
    if path.exists() {
        match read_json_file(&path) {
            Some(existing) => {
                if report_integrity_issues(&existing).is_empty() && existing.get("report_digest").and_then(Value::as_str) == Some(digest.as_str()) {
                    return Ok((0, make_receipt(true)?));
                }
                return Err(err_at("NF-AD-009", "$.report.id", format!("diff 报告 {id} 已存在且摘要/内容不同：旧报告不可变，不覆盖（换输入重跑或换报告；旧报告保留）")));
            }
            None => return Err(err_at("NF-AD-009", &rel, "已存在的 diff 报告文件不是合法 JSON；拒绝覆盖旧报告")),
        }
    }
    let bytes = match canonical_bytes(&report) { Ok(b) => b, Err(e) => return Err(err("NF-AD-010", format!("报告无法 canonical 序列化：{}", e.message))) };
    write_atomic(&dir, &path, &bytes)?;
    Ok((0, make_receipt(false)?))
}

// ================================================================ explicit accept + acceptance records

fn accept_id_for(report_digest: &str, side: &str) -> String {
    let d = digest_value(&json!({"report_digest": report_digest, "side": side})).unwrap_or_default();
    format!("ac_{}", &d[..16.min(d.len())])
}

fn accept_digest_of(rec: &Value) -> String {
    let mut c = rec.clone();
    if let Some(o) = c.as_object_mut() { o.remove("accept_digest"); }
    digest_value(&c).unwrap_or_default()
}

pub fn accept_integrity_issues(rec: &Value) -> Vec<Value> {
    let mut issues: Vec<Value> = Vec::new();
    for i in validate(ACCEPT_SCHEMA, rec) {
        push_issue(&mut issues, "schema_invalid", &i.path, i.message, "按 app/schema/nf-diff-accept.schema.json 修复/重新显式 accept");
    }
    let computed = accept_digest_of(rec);
    let recorded = rec.get("accept_digest").and_then(Value::as_str).unwrap_or("");
    if recorded != computed {
        push_issue(&mut issues, "accept_digest_mismatch", "$.accept_digest",
            format!("accept_digest 与内容复算不一致：记录 {recorded}，复算 {computed}"),
            "不得手改接受记录；重新显式 accept");
    }
    let rd = rec.get("report_digest").and_then(Value::as_str).unwrap_or("");
    let side = rec.get("side").and_then(Value::as_str).unwrap_or("");
    let expect_id = accept_id_for(rd, side);
    let aid = rec.get("id").and_then(Value::as_str).unwrap_or("");
    if aid != expect_id {
        push_issue(&mut issues, "accept_id_mismatch", "$.id",
            format!("接受记录 id 与 report_digest/side 派生不一致：记录 {aid}，复算 {expect_id}"),
            "id = ac_ + sha256(canonical({report_digest,side}))[:16]；不得手改");
    }
    issues
}

fn build_pointer(rec: &Value) -> Value {
    let mut p = json!({
        "schema": POINTER_SCHEMA_ID,
        "acceptance_id": rec.get("id").cloned().unwrap_or(Value::Null),
        "report_id": rec.get("report_id").cloned().unwrap_or(Value::Null),
        "report_digest": rec.get("report_digest").cloned().unwrap_or(Value::Null),
        "side": rec.get("side").cloned().unwrap_or(Value::Null),
        "chosen": rec.get("chosen").cloned().unwrap_or(Value::Null),
        "accepted_by": rec.get("accepted_by").cloned().unwrap_or(Value::Null),
        "reason": rec.get("reason").cloned().unwrap_or(Value::Null),
        "at": rec.get("at").cloned().unwrap_or(Value::Null),
    });
    let d = digest_value(&p).unwrap_or_default();
    p["pointer_digest"] = json!(d);
    p
}

pub fn pointer_integrity_issues(p: &Value) -> Vec<Value> {
    let mut issues: Vec<Value> = Vec::new();
    if p.get("schema").and_then(Value::as_str) != Some(POINTER_SCHEMA_ID) {
        push_issue(&mut issues, "pointer_schema", "$.schema", format!("交付指针 schema 应为 {POINTER_SCHEMA_ID}"), "不手改 current.json；重新显式 accept");
    }
    let aid = p.get("acceptance_id").and_then(Value::as_str).unwrap_or("");
    if !valid_accept_id(aid) { push_issue(&mut issues, "pointer_acceptance_id", "$.acceptance_id", format!("pointer.acceptance_id 非法：{aid:?}"), "重新显式 accept"); }
    let side_ok = matches!(p.get("side").and_then(Value::as_str), Some("from") | Some("to"));
    if !side_ok { push_issue(&mut issues, "pointer_side", "$.side", "pointer.side 必须是 from|to", "重新显式 accept"); }
    let mut c = p.clone();
    if let Some(o) = c.as_object_mut() { o.remove("pointer_digest"); }
    let computed = digest_value(&c).unwrap_or_default();
    let recorded = p.get("pointer_digest").and_then(Value::as_str).unwrap_or("");
    if recorded != computed {
        push_issue(&mut issues, "pointer_digest_mismatch", "$.pointer_digest",
            format!("pointer_digest 与内容复算不一致：记录 {recorded}，复算 {computed}"),
            "不手改 current.json；重新显式 accept");
    }
    issues
}

fn ensure_pointer(root: &Path, rec: &Value) -> Result<bool, CoreError> {
    let dir = root.join(ACCEPT_DIR);
    let pp = dir.join(POINTER_FILE);
    let want = rec.get("id").and_then(Value::as_str).unwrap_or("");
    if let Some(p) = read_json_file(&pp) {
        if pointer_integrity_issues(&p).is_empty() && p.get("acceptance_id").and_then(Value::as_str) == Some(want) {
            return Ok(false);
        }
    }
    let pointer = build_pointer(rec);
    let bytes = canonical_bytes(&pointer).map_err(|e| err("NF-AD-010", format!("pointer 无法 canonical 序列化：{}", e.message)))?;
    write_atomic(&dir, &pp, &bytes)?;
    Ok(true)
}

pub fn diff_accept_op(req: &Value) -> OpOutcome {
    if !req.is_object() { return Err(err_at("NF-AD-001", "$", "diff-accept 请求必须是 JSON object")); }
    let root = require_root(req)?;
    let id = match req.get("id").and_then(Value::as_str) {
        Some(s) if valid_report_id(s) => s.to_string(),
        Some(s) => return Err(err_at("NF-AD-001", "$.id", format!("report id 非法：{s:?}（应为 ad_+16位小写hex）"))),
        None => return Err(err_at("NF-AD-001", "$.id", "缺 id（要显式接受的已保存 diff 报告 id）")),
    };
    let side = match req.get("side").and_then(Value::as_str) {
        Some(s) if s == "from" || s == "to" => s.to_string(),
        _ => return Err(err_at("NF-AD-011", "$.side", "接受 diff 结果被拒绝：必须显式给 side=from 或 side=to（不默认选边/不自动选新）")),
    };
    if !matches!(req.get("confirm"), Some(Value::Bool(true))) {
        return Err(err_at("NF-AD-012", "$.confirm", "接受 diff 结果被拒绝：缺少显式 confirm=true（CLI --confirm；MCP 还需 params._meta.consent=true + edit grant）"));
    }
    let report_path = root.join(REPORT_DIR).join(format!("{id}.json"));
    let report = read_json_file(&report_path).ok_or_else(|| err_at("NF-AD-006", "$.id", format!("diff 报告不存在/不可读/不是合法 JSON：{REPORT_DIR}/{id}.json")))?;
    let issues = report_integrity_issues(&report);
    if !issues.is_empty() {
        let f = &issues[0];
        return Err(err_at("NF-AD-005", f.get("path").and_then(Value::as_str).unwrap_or("$"),
            format!("接受 diff 结果被拒绝：报告校验失败（{} 个 issue）：[{}] {}（被改/不自洽的报告不得接受）", issues.len(),
                f.get("code").and_then(Value::as_str).unwrap_or(""), f.get("message").and_then(Value::as_str).unwrap_or(""))));
    }
    let (checked, all_current) = inputs_current(&report, &root);
    if !all_current {
        let stale_sides: Vec<String> = checked.iter().filter(|c| c.get("match").and_then(Value::as_bool) != Some(true))
            .map(|c| c.get("side").and_then(Value::as_str).unwrap_or("").to_string()).collect();
        return Err(err_at("NF-AD-013", "$.id", format!("接受 diff 结果被拒绝：报告已 stale（{} 的输入缺失或内容 digest 已变）；重新 nf diff build 对照当前输入再显式 accept，旧报告保留", stale_sides.join("/"))));
    }
    let report_digest = report.get("report_digest").and_then(Value::as_str).unwrap_or("").to_string();
    let acc_id = accept_id_for(&report_digest, &side);
    let dir = root.join(ACCEPT_DIR);
    let acc_path = dir.join(format!("{acc_id}.json"));
    if acc_path.is_file() {
        let existing = read_json_file(&acc_path).ok_or_else(|| err_at("NF-AD-014", "$.id", format!("已有接受记录 {acc_id} 不可读/不是 JSON；拒绝覆盖")))?;
        let ei = accept_integrity_issues(&existing);
        if !ei.is_empty() {
            return Err(err_at("NF-AD-014", "$.id", format!("已有接受记录 {acc_id} 校验失败（{} 个 issue：[{}] {}）；冲突/损坏不覆盖", ei.len(), ei[0].get("code").and_then(Value::as_str).unwrap_or(""), ei[0].get("message").and_then(Value::as_str).unwrap_or(""))));
        }
        if existing.get("report_id").and_then(Value::as_str) != Some(id.as_str())
            || existing.get("report_digest").and_then(Value::as_str) != Some(report_digest.as_str())
            || existing.get("side").and_then(Value::as_str) != Some(side.as_str()) {
            return Err(err_at("NF-AD-014", "$.id", format!("接受记录 {acc_id} 与本次 report/side 不一致（冲突）；拒绝覆盖")));
        }
        // 幂等：同一 report+side 的接受记录不重写（at/by/reason 保持首次）；仅当交付指针缺失/被改/指向别处时把它指回当前接受
        let _ = ensure_pointer(&root, &existing)?;
        return Ok((0, existing));
    }
    let at = req.get("at").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty()).map(str::to_string).unwrap_or_else(now_iso);
    let by = req.get("by").and_then(Value::as_str).or_else(|| req.get("accepted_by").and_then(Value::as_str)).map(str::trim).filter(|s| !s.is_empty()).unwrap_or("user").to_string();
    let reason = req.get("reason").and_then(Value::as_str).map(|s| s.trim().to_string()).unwrap_or_default();
    let side_summary = |s: &str| -> Value {
        let inp = report.pointer(&format!("/inputs/{s}")).cloned().unwrap_or(Value::Null);
        json!({"kind": inp.get("kind").cloned().unwrap_or(Value::Null), "ref": inp.get("ref").cloned().unwrap_or(Value::Null), "digest": inp.get("digest").cloned().unwrap_or(Value::Null), "form": inp.get("form").cloned().unwrap_or(Value::Null)})
    };
    let other = if side == "from" { "to" } else { "from" };
    let sm = report.get("summary").cloned().unwrap_or_else(|| json!({}));
    let mut record = json!({
        "schema": ACCEPT_SCHEMA_ID, "id": acc_id, "report_id": id, "report_digest": report_digest,
        "side": side, "chosen": side_summary(&side), "other": side_summary(other),
        "accepted_by": by, "reason": reason, "at": at,
        "report_summary": { "changed": sm.get("changed").cloned().unwrap_or(json!(0)), "added": sm.get("added").cloned().unwrap_or(json!(0)), "removed": sm.get("removed").cloned().unwrap_or(json!(0)), "identical": sm.get("identical").cloned().unwrap_or(json!(false)) },
    });
    let dg = digest_value(&record).unwrap_or_default();
    record["accept_digest"] = json!(dg);
    if let Some(i) = validate(ACCEPT_SCHEMA, &record).into_iter().next() {
        return Err(err("NF-AD-014", format!("nf-diff-accept/1 自检失败：{}（path={}）", i.message, i.path)));
    }
    let bytes = canonical_bytes(&record).map_err(|e| err("NF-AD-010", format!("接受记录无法 canonical 序列化：{}", e.message)))?;
    write_atomic(&dir, &acc_path, &bytes)?;
    let _ = ensure_pointer(&root, &record)?;
    Ok((0, record))
}

pub fn diff_acceptance_list_op(req: &Value) -> OpOutcome {
    let root = require_root(req)?;
    let dir = root.join(ACCEPT_DIR);
    let mut rows: Vec<Value> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    if dir.is_dir() {
        let mut paths: Vec<PathBuf> = fs::read_dir(&dir).ok().into_iter().flatten().flatten().map(|e| e.path())
            .filter(|p| p.extension().and_then(|x| x.to_str()) == Some("json"))
            .filter(|p| p.file_name().and_then(|x| x.to_str()) != Some(POINTER_FILE)).collect();
        paths.sort();
        for p in paths {
            let rel = format!("{ACCEPT_DIR}/{}", p.file_name().and_then(|x| x.to_str()).unwrap_or("?"));
            let stem = p.file_stem().and_then(|x| x.to_str()).unwrap_or("").to_string();
            let rec = match read_json_file(&p) {
                Some(v) if v.is_object() => v,
                _ => { invalid.push(json!({"path": rel, "code": "bad_json", "message": "接受记录不可读或不是 JSON object"})); continue; }
            };
            let issues = accept_integrity_issues(&rec);
            let name_ok = valid_accept_id(&stem);
            if !name_ok { invalid.push(json!({"path": rel, "code": "bad_accept_id", "message": format!("接受记录文件名不是合法 accept id：{stem}")})); }
            rows.push(json!({
                "id": rec.get("id").cloned().unwrap_or(Value::Null), "path": rel, "valid": issues.is_empty() && name_ok, "issues_count": issues.len(),
                "report_id": rec.get("report_id").cloned().unwrap_or(Value::Null), "report_digest": rec.get("report_digest").cloned().unwrap_or(Value::Null),
                "side": rec.get("side").cloned().unwrap_or(Value::Null), "chosen": rec.get("chosen").cloned().unwrap_or(Value::Null),
                "accepted_by": rec.get("accepted_by").cloned().unwrap_or(Value::Null), "at": rec.get("at").cloned().unwrap_or(Value::Null),
                "reason": rec.get("reason").cloned().unwrap_or(Value::Null), "accept_digest": rec.get("accept_digest").cloned().unwrap_or(Value::Null),
            }));
        }
    }
    rows.sort_by(|a, b| a["id"].as_str().unwrap_or("").cmp(b["id"].as_str().unwrap_or("")));
    let mut current = Value::Null;
    let pp = dir.join(POINTER_FILE);
    if pp.is_file() {
        match read_json_file(&pp) {
            Some(p) => {
                let mut issues = pointer_integrity_issues(&p);
                let aid = p.get("acceptance_id").and_then(Value::as_str).unwrap_or("").to_string();
                if valid_accept_id(&aid) {
                    match read_json_file(&dir.join(format!("{aid}.json"))) {
                        Some(a) => {
                            let ai = accept_integrity_issues(&a);
                            if !ai.is_empty() { issues.push(json!({"code": "pointer_target_invalid", "path": format!("{ACCEPT_DIR}/{aid}.json"), "message": format!("指针指向的接受记录 {aid} 校验失败")})); }
                            if a.get("report_digest") != p.get("report_digest") || a.get("side") != p.get("side") { issues.push(json!({"code": "pointer_target_mismatch", "path": format!("{ACCEPT_DIR}/{aid}.json"), "message": "指针的 report_digest/side 与接受记录不一致"})); }
                        }
                        None => issues.push(json!({"code": "pointer_target_missing", "path": format!("{ACCEPT_DIR}/{aid}.json"), "message": format!("指针指向的接受记录 {aid} 不存在")})),
                    }
                }
                current = json!({"valid": issues.is_empty(), "pointer": p, "issues": issues});
            }
            None => { current = json!({"valid": false, "pointer": Value::Null, "issues": [{"code": "bad_pointer_json", "path": format!("{ACCEPT_DIR}/{POINTER_FILE}"), "message": "current.json 不可读或不是合法 JSON"}]}); }
        }
    }
    let out = json!({"schema": "nf-diff-acceptance-list/1", "root": root.to_string_lossy().replace('\\', "/"), "count": rows.len(), "acceptances": rows, "current": current, "invalid": invalid});
    if let Some(i) = validate(ACCEPT_LIST_SCHEMA, &out).into_iter().next() {
        return Err(err("NF-AD-005", format!("nf-diff-acceptance-list/1 自检失败：{}（path={}）", i.message, i.path)));
    }
    Ok((0, out))
}

pub fn diff_acceptance_show_op(req: &Value) -> OpOutcome {
    let root = require_root(req)?;
    let dir = root.join(ACCEPT_DIR);
    let id_arg = req.get("id").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty());
    let acc_id: Option<String> = match id_arg {
        Some(s) if valid_accept_id(s) => Some(s.to_string()),
        Some("current") | None => {
            let pp = dir.join(POINTER_FILE);
            if !pp.is_file() { return Err(err_at("NF-AD-015", "$.id", "还没有当前交付版指针（先显式 nf diff accept <report_id> --side from|to --confirm）")); }
            let p = read_json_file(&pp).ok_or_else(|| err_at("NF-AD-014", "$", format!("{ACCEPT_DIR}/{POINTER_FILE} 不可读或不是合法 JSON")))?;
            let pi = pointer_integrity_issues(&p);
            if !pi.is_empty() { return Err(err_at("NF-AD-014", "$", format!("当前交付指针校验失败（{} 个 issue：[{}] {}）；不手改，重新显式 accept", pi.len(), pi[0].get("code").and_then(Value::as_str).unwrap_or(""), pi[0].get("message").and_then(Value::as_str).unwrap_or("")))); }
            Some(p.get("acceptance_id").and_then(Value::as_str).unwrap_or("").to_string())
        }
        Some(s) => return Err(err_at("NF-AD-001", "$.id", format!("acceptance id 非法：{s:?}（ac_+16位小写hex，或 current/省略）"))),
    };
    let aid = acc_id.unwrap_or_default();
    let rec = read_json_file(&dir.join(format!("{aid}.json"))).ok_or_else(|| err_at("NF-AD-015", "$.id", format!("接受记录不存在或不是合法 JSON：{ACCEPT_DIR}/{aid}.json")))?;
    let issues = accept_integrity_issues(&rec);
    if !issues.is_empty() {
        let f = &issues[0];
        return Err(err_at("NF-AD-014", "$.id", format!("接受记录校验失败（{} 个 issue）：[{}] {}；被改的接受记录不得冒充有效", issues.len(), f.get("code").and_then(Value::as_str).unwrap_or(""), f.get("message").and_then(Value::as_str).unwrap_or(""))));
    }
    Ok((0, rec))
}

// ================================================================ source jump-back

fn short(s: &str, n: usize) -> String {
    if s.chars().count() <= n { s.to_string() } else { let mut out: String = s.chars().take(n).collect(); out.push('…'); out }
}

fn resolve_source_ref(root: &Path, side: &str, r: &Value) -> Value {
    let kind = r.get("kind").and_then(Value::as_str).unwrap_or("");
    let path = r.get("path").and_then(Value::as_str).unwrap_or("");
    let digest = r.get("digest").and_then(Value::as_str).unwrap_or("");
    let locator = r.get("locator").and_then(Value::as_str).unwrap_or("").to_string();
    let mut out = json!({"side": side, "kind": kind, "ref": r.get("ref").cloned().unwrap_or(Value::Null), "path": path, "digest": digest, "locator": locator, "state": "missing", "resolved": false, "actual": Value::Null, "excerpt": Value::Null});
    if kind == "run_fragment" {
        if crate::fsutil::validate_rel_path(path).is_ok() {
            if let Some(prov) = read_json_file(&root.join(path)) {
                let run_rel = path.trim_end_matches("/provenance.json");
                let artifact = r.get("artifact").and_then(Value::as_str).map(str::to_string)
                    .unwrap_or_else(|| format!("{run_rel}/{}", prov.get("artifact").and_then(Value::as_str).unwrap_or("result.md")));
                if crate::fsutil::validate_rel_path(&artifact).is_ok() {
                    if let Ok(bytes) = fs::read(root.join(&artifact)) {
                        let actual = sha256_hex(&bytes);
                        let prov_ad = prov.get("artifact_digest").and_then(Value::as_str).unwrap_or("");
                        let dig_ok = digest.is_empty() || digest == actual;
                        let fresh = actual == prov_ad && dig_ok;
                        out["resolved"] = json!(true);
                        out["actual"] = json!(actual);
                        out["state"] = json!(if fresh { "fresh" } else { "stale" });
                        let fid = r.get("fragment_id").and_then(Value::as_str).or_else(|| r.get("ref").and_then(Value::as_str)).unwrap_or("");
                        if let Some(fr) = prov.get("fragments").and_then(Value::as_array).and_then(|a| a.iter().find(|f| f.get("fragment_id").and_then(Value::as_str) == Some(fid))) {
                            if let Some(q) = fr.get("quote").and_then(Value::as_str) { out["excerpt"] = json!(short(q, 280)); }
                        }
                    }
                }
            }
        }
    } else if kind == "output_file" || kind == "run_output" || kind == "input" {
        if !path.is_empty() && crate::fsutil::validate_rel_path(path).is_ok() {
            if let Ok(bytes) = fs::read(root.join(path)) {
                let actual = sha256_hex(&bytes);
                let fresh = digest.is_empty() || digest == actual;
                out["resolved"] = json!(true);
                out["actual"] = json!(actual);
                out["state"] = json!(if fresh { "fresh" } else { "stale" });
                let s = String::from_utf8_lossy(&bytes);
                out["excerpt"] = json!(short(&s, 200));
            }
        }
    } else {
        let base = path.split('#').next().unwrap_or(path);
        if crate::fsutil::validate_rel_path(base).is_ok() {
            if let Some(doc) = read_json_file(&root.join(base)) {
                let actual: Option<String> = match kind {
                    "point_unit" => doc.get("point_digest").and_then(Value::as_str).map(str::to_string),
                    "computed_number" => doc.get("computed_digest").and_then(Value::as_str).map(str::to_string),
                    "quantity" => doc.pointer("/quantity/display_digest").and_then(Value::as_str).map(str::to_string),
                    "projection_graph" => doc.get("projection_digest").and_then(Value::as_str).map(str::to_string),
                    "card_deck" => doc.get("deck_digest").and_then(Value::as_str).map(str::to_string),
                    "qa_set" => doc.get("set_digest").and_then(Value::as_str).map(str::to_string),
                    _ => None,
                };
                let fresh = actual.is_some() && (digest.is_empty() || actual.as_deref() == Some(digest));
                out["resolved"] = json!(true);
                out["actual"] = json!(actual.clone().unwrap_or_default());
                out["state"] = json!(if fresh { "fresh" } else { "stale" });
                let ex = match kind {
                    "point_unit" => doc.get("statement").and_then(Value::as_str).map(|s| short(s, 280)),
                    "computed_number" => doc.pointer("/result/display").and_then(Value::as_str).map(|s| short(s, 280)),
                    "quantity" => doc.pointer("/quantity/display").and_then(Value::as_str).map(|s| short(s, 280)),
                    _ => doc.get("title").and_then(Value::as_str).map(|s| short(s, 280)),
                };
                if let Some(e) = ex { out["excerpt"] = json!(e); }
            }
        }
    }
    out
}

pub fn diff_source_op(req: &Value) -> OpOutcome {
    let root = require_root(req)?;
    let report = resolve_report_req(req, Some(&root))?;
    let ri = report_integrity_issues(&report);
    if !ri.is_empty() {
        let f = &ri[0];
        return Err(err_at("NF-AD-005", f.get("path").and_then(Value::as_str).unwrap_or("$"),
            format!("diff 报告校验失败（{} 个 issue）：[{}] {}；被改/不自洽的报告不做回源", ri.len(),
                f.get("code").and_then(Value::as_str).unwrap_or(""), f.get("message").and_then(Value::as_str).unwrap_or(""))));
    }
    let changes = report.get("changes").and_then(Value::as_array).cloned().unwrap_or_default();
    let change = if let Some(cid) = req.get("change_id").and_then(Value::as_str).filter(|s| !s.is_empty()) {
        changes.iter().find(|c| c.get("id").and_then(Value::as_str) == Some(cid)).cloned()
            .ok_or_else(|| err_at("NF-AD-001", "$.change_id", format!("报告里没有 change_id={cid}（看 report.changes[].id）")))?
    } else if let Some(cp) = req.get("change_path").and_then(Value::as_str).filter(|s| !s.is_empty()) {
        changes.iter().find(|c| c.get("path").and_then(Value::as_str) == Some(cp)).cloned()
            .ok_or_else(|| err_at("NF-AD-001", "$.change_path", format!("报告里没有 change.path={cp}（看 report.changes[].path）")))?
    } else {
        return Err(err_at("NF-AD-001", "$.change_id", "diff-source 需要 change_id 或 change_path（看 report.changes[]）"));
    };
    let side_filter = req.get("side").and_then(Value::as_str).filter(|s| !s.is_empty()).unwrap_or("both");
    if !["both", "before", "after"].contains(&side_filter) { return Err(err_at("NF-AD-001", "$.side", "side 必须是 both|before|after")); }
    let mut sides: Vec<Value> = Vec::new();
    let mut sources: Vec<Value> = Vec::new();
    let mut issues: Vec<Value> = Vec::new();
    for side in ["before", "after"] {
        if side_filter != "both" && side_filter != side { continue; }
        let Some(u) = change.get(side).filter(|v| v.is_object()) else { continue; };
        let refs = u.get("source_refs").and_then(Value::as_array).cloned().unwrap_or_default();
        sides.push(json!({"side": side, "kind": u.get("kind").cloned().unwrap_or(Value::Null), "key": u.get("key").cloned().unwrap_or(Value::Null), "digest": u.get("digest").cloned().unwrap_or(Value::Null), "text": u.get("text").cloned().unwrap_or(Value::Null), "refs_count": refs.len()}));
        for r in &refs {
            let rr = resolve_source_ref(&root, side, r);
            let st = rr.get("state").and_then(Value::as_str).unwrap_or("").to_string();
            if st != "fresh" {
                issues.push(json!({"code": "source_not_fresh", "path": format!("changes[{}].{}.source_refs", change.get("id").and_then(Value::as_str).unwrap_or(""), side), "message": format!("来源无法回钉到当前新鲜内容：state={st} kind={} path={}", rr.get("kind").cloned().unwrap_or(Value::Null), rr.get("path").cloned().unwrap_or(Value::Null))}));
            }
            sources.push(rr);
        }
    }
    let total = sources.len();
    let fresh = sources.iter().filter(|s| s.get("state").and_then(Value::as_str) == Some("fresh")).count();
    let stale = sources.iter().filter(|s| s.get("state").and_then(Value::as_str) == Some("stale")).count();
    let missing = total - fresh - stale;
    let mut out = json!({
        "schema": "nf-assembly-diff-source/1",
        "report_id": report.get("id").cloned().unwrap_or(Value::Null), "report_digest": report.get("report_digest").cloned().unwrap_or(Value::Null),
        "change_id": change.get("id").cloned().unwrap_or(Value::Null), "path": change.get("path").cloned().unwrap_or(Value::Null),
        "kind": change.get("kind").cloned().unwrap_or(Value::Null), "state": change.get("state").cloned().unwrap_or(Value::Null),
        "sides": sides, "sources": sources,
        "summary": {"total": total, "fresh": fresh, "stale": stale, "missing": missing},
        "issues": issues,
    });
    let sd = digest_value(&out).unwrap_or_default();
    out["source_digest"] = json!(sd);
    if let Some(i) = validate(SOURCE_SCHEMA, &out).into_iter().next() {
        return Err(err("NF-AD-005", format!("nf-assembly-diff-source/1 自检失败：{}（path={}）", i.message, i.path)));
    }
    Ok((0, out))
}
