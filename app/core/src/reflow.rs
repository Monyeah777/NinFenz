//! V6-11 产出→做法回槽向导：nf-recipe-reflow/1 源门 / 选区 / 决定 / 校验 / 回放 / 入库。
//!
//! 纪律：只从有 lineage 的块化真实产出出发（order@rev → run → provenance → artifact → blocks）；
//! 没有 artifact 正文 / 块文档 → fail-closed（NF-RFL-002），绝不从 digest 壳编内容。
//! 源、决定、回放、目标全部进 reflow_digest；state 与 reflow_digest 自身不进摘要。

use crate::canonical::{canonical_bytes, canonical_string, digest_value, sha256_hex};
use crate::error::{CoreError, OpOutcome};
use crate::ops::{req_value, usage};
use crate::schema::validate;
use serde_json::{json, Map, Value};
use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::{Path, PathBuf};

const REFLOW_SCHEMA: &str = "nf-recipe-reflow";
const CHECK_SCHEMA: &str = "nf-recipe-reflow-check";

fn s<'a>(v: &'a Value, k: &str) -> &'a str {
    v.get(k).and_then(Value::as_str).unwrap_or("")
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

fn is_hex64(s: &str) -> bool {
    s.len() == 64 && s.bytes().all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
}

fn is_slot_id(s: &str) -> bool {
    if let Some(rest) = s.strip_prefix("SLT-") {
        (2..=5).contains(&rest.len()) && rest.bytes().all(|b| b.is_ascii_digit())
    } else {
        false
    }
}

fn is_asset_id(s: &str) -> bool {
    if let Some(rest) = s.strip_prefix("a_") {
        if rest.is_empty() || rest.len() > 63 {
            return false;
        }
        let b = rest.as_bytes();
        if !(b[0].is_ascii_lowercase() || b[0].is_ascii_digit()) {
            return false;
        }
        b.iter().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || *c == b'-')
    } else {
        false
    }
}

fn utf16_len(s: &str) -> usize {
    s.encode_utf16().count()
}

fn utf16_slice(s: &str, start: usize, end: usize) -> Option<String> {
    if start > end {
        return None;
    }
    let units: Vec<u16> = s.encode_utf16().collect();
    if end > units.len() {
        return None;
    }
    String::from_utf16(&units[start..end]).ok()
}

fn asset_id_for(digest: &str) -> String {
    let h = sha256_hex(format!("nf-asset:{digest}").as_bytes());
    format!("a_rfl-{}", &h[..12])
}

fn canon_role(raw: &str) -> Option<&'static str> {
    match raw {
        "slot" | "variable" | "variable_slot" | "slot_content" => Some("slot"),
        "fixed" | "constant" | "literal" => Some("fixed"),
        "asset" | "reuse" | "reusable_asset" => Some("asset"),
        "rule" | "constraint" | "check" => Some("rule"),
        "omit" | "discard" | "drop" => Some("omit"),
        _ => None,
    }
}

fn canon_slot_kind(raw: &str) -> Option<&'static str> {
    match raw {
        "text" | "str" | "string" | "markdown" => Some("text"),
        "list" | "bullets" => Some("list"),
        "table" => Some("table"),
        "code" | "code_block" => Some("code"),
        "json" => Some("json"),
        _ => None,
    }
}

fn canon_asset_kind(raw: &str) -> Option<&'static str> {
    match raw {
        "text" | "string" | "markdown" => Some("text"),
        "file" | "document" => Some("file"),
        "image" | "figure" | "picture" => Some("image"),
        "fragment" | "snippet" => Some("fragment"),
        "quote" | "callout" => Some("quote"),
        _ => None,
    }
}

fn constraint_valid(c: &Value) -> Result<(), String> {
    let op = s(c, "op");
    let value = c.get("value");
    match op {
        "min_chars" | "max_chars" | "max_tokens" => match value {
            Some(v) if v.as_u64().map(|n| n >= 1).unwrap_or(false) => Ok(()),
            Some(_) => Err(format!("{op} 的 value 必须是正整数")),
            None => Err(format!("{op} 缺 value")),
        },
        "pattern" | "starts_with" | "ends_with" => match value {
            Some(Value::String(_)) => Ok(()),
            _ => Err(format!("{op} 的 value 必须是字符串")),
        },
        "non_empty" => Ok(()),
        other => Err(format!("未知 constraint op {other}")),
    }
}

fn compute_reflow_digest(doc: &Value) -> Result<String, CoreError> {
    let mut m = doc.as_object().cloned().unwrap_or_default();
    m.remove("reflow_digest");
    m.remove("state");
    digest_value(&Value::Object(m))
}

fn compute_target(source: &Value, decisions: &Value) -> Result<Value, CoreError> {
    let seed = digest_value(&json!({"schema": "nf-recipe-reflow-plan/1", "source": source, "decisions": decisions}))?;
    let s12 = &seed[..12];
    let mut assets: Vec<Value> = Vec::new();
    let mut rules: Vec<Value> = Vec::new();
    let mut rn = 0usize;
    if let Some(ds) = decisions.as_array() {
        for d in ds {
            match s(d, "role") {
                "asset" => {
                    let id = s(d.get("asset").unwrap_or(&Value::Null), "id");
                    let v = json!(id);
                    if !assets.iter().any(|x| x == &v) {
                        assets.push(v);
                    }
                }
                "rule" => {
                    rn += 1;
                    rules.push(json!(format!("A-{rn:02}")));
                }
                _ => {}
            }
        }
    }
    Ok(json!({
        "recipe": {"id": format!("rcp-rfl-{s12}"), "version": "0.1.0"},
        "template": {"id": format!("tpl-rfl-{s12}"), "version": "0.1.0"},
        "spec": {"id": format!("rfl-spec-{s12}"), "version": "0.1.0"},
        "graph": {"id": format!("rfl-graph-{s12}"), "version": "0.1.0"},
        "asset_refs": assets,
        "rule_refs": rules
    }))
}

fn replay_inputs_from_decisions(decisions: &Value) -> BTreeMap<String, String> {
    let mut out = BTreeMap::new();
    if let Some(ds) = decisions.as_array() {
        for d in ds {
            if s(d, "role") == "slot" {
                if let Some(sp) = d.get("slot") {
                    let id = s(sp, "slot_id");
                    if !id.is_empty() {
                        out.insert(id.to_string(), s(sp, "example").to_string());
                    }
                }
            }
        }
    }
    out
}

fn is_safe_relative(p: &str) -> bool {
    if p.is_empty() || p.starts_with('/') || p.starts_with('\\') || p.contains('\\') || p.contains(':') {
        return false;
    }
    !p.split('/').any(|seg| seg.is_empty() || seg == "." || seg == "..")
}

struct RawBlock {
    id: String,
    ty: String,
    hash: String,
    text: String,
}

fn walk_sdir(v: &Value, out: &mut Vec<RawBlock>) {
    let text = s(v, "text");
    if !text.trim().is_empty() {
        out.push(RawBlock {
            id: s(v, "id").to_string(),
            ty: s(v, "type").to_string(),
            hash: s(v, "hash").to_string(),
            text: text.to_string(),
        });
    }
    if let Some(cs) = v.get("children").and_then(Value::as_array) {
        for c in cs {
            walk_sdir(c, out);
        }
    }
}

fn first_error_message(v: &Value) -> String {
    v.get("issues")
        .and_then(Value::as_array)
        .and_then(|a| a.iter().find(|i| s(i, "severity") == "error"))
        .map(|i| format!("{} @ {}", s(i, "message"), s(i, "path")))
        .unwrap_or_else(|| "校验失败".to_string())
}

fn digest_for_rule(text: &str, compare_rule: &str) -> Result<String, String> {
    match compare_rule {
        "exact_bytes" => Ok(sha256_hex(text.as_bytes())),
        "canonical_json" => {
            let v: Value = serde_json::from_str(text).map_err(|e| format!("不是合法 JSON：{e}"))?;
            let cs = canonical_string(&v).map_err(|e| e.message)?;
            Ok(sha256_hex(cs.as_bytes()))
        }
        other => Err(format!("未知 compare_rule {other}（只收 exact_bytes / canonical_json）")),
    }
}

fn build_source(
    order: &Value,
    run: &Value,
    provenance: &Value,
    artifact_text: &str,
    document: &Value,
    iade_blocks: Option<&Vec<Value>>,
    compare_rule: &str,
    pack_ref: Option<Value>,
) -> Result<Value, CoreError> {
    // ---- order gate
    if let Some(first) = validate("nf-production-order", order).first() {
        return Err(err("NF-RFL-001", format!("订单不满足 nf-production-order/1：{} @ {}", first.message, first.path), &first.path));
    }
    if let Some(first) = crate::production_order::check_invariants(order).first() {
        return Err(err("NF-RFL-001", format!("订单不变量不成立：{} @ {}", first.message, first.path), &first.path));
    }
    let oid = s(order, "id").to_string();
    let rev = order.get("revision").and_then(Value::as_u64).unwrap_or(0);
    // ---- run gate (completed + recorded in order.runs)
    if let Some(first) = validate("nf-run-state", run).first() {
        return Err(err("NF-RFL-001", format!("run.json 不满足 nf-run-state：{} @ {}", first.message, first.path), &first.path));
    }
    if s(run, "status") != "completed" {
        return Err(err("NF-RFL-001", format!("run 状态是 {}，只对 completed run 回槽", s(run, "status")), "$.status"));
    }
    let run_id = s(run, "run_id").to_string();
    let oref = run.get("order_ref").cloned().unwrap_or(Value::Null);
    if s(&oref, "order_id") != oid || oref.get("revision").and_then(Value::as_u64) != Some(rev) {
        return Err(err("NF-RFL-001", "run.order_ref 与当前订单 id/revision 不一致（先 release 并让 run 入单）", "$.run.order_ref"));
    }
    let entry = arr(order, "runs")
        .iter()
        .find(|r| s(r, "run_id") == run_id)
        .cloned()
        .ok_or_else(|| err("NF-RFL-001", format!("order.runs 未登记 run {run_id}（run 未入单/不是当前 revision）"), "$.runs"))?;
    let run_dir = s(&entry, "run_dir").to_string();
    if !is_safe_relative(&run_dir) {
        return Err(err("NF-RFL-003", format!("order.runs[].run_dir 不是安全相对路径：{run_dir}"), "$.runs"));
    }
    if entry.get("revision").and_then(Value::as_u64) != Some(rev) {
        return Err(err("NF-RFL-001", "order.runs 里该 run 的 revision 与当前 revision 不一致", "$.runs"));
    }
    let order_digest = digest_value(order)?;

    // ---- provenance gate
    if let Some(first) = validate("nf-provenance", provenance).first() {
        return Err(err("NF-RFL-003", format!("provenance 不满足 nf-provenance/1：{} @ {}", first.message, first.path), &first.path));
    }
    let prov_digest_declared = s(provenance, "provenance_digest").to_string();
    let mut pm = provenance.as_object().cloned().unwrap_or_default();
    pm.remove("provenance_digest");
    let prov_digest_calc = digest_value(&Value::Object(pm))?;
    if prov_digest_declared != prov_digest_calc {
        return Err(err("NF-RFL-003", format!("provenance_digest 不符（声明 {prov_digest_declared} ≠ 实际 {prov_digest_calc}）：provenance 被改"), "$.provenance.provenance_digest"));
    }
    let pref = provenance.get("order_ref").cloned().unwrap_or(Value::Null);
    if s(&pref, "order_id") != oid || pref.get("revision").and_then(Value::as_u64) != Some(rev) {
        return Err(err("NF-RFL-003", "provenance.order_ref 与订单 id/revision 不一致", "$.provenance.order_ref"));
    }
    if s(provenance, "run_id") != run_id {
        return Err(err("NF-RFL-003", format!("provenance.run_id={} 与 run.run_id={run_id} 不一致", s(provenance, "run_id")), "$.provenance.run_id"));
    }
    let artifact_name = s(provenance, "artifact").to_string();
    if !is_safe_relative(&artifact_name) {
        return Err(err("NF-RFL-003", format!("provenance.artifact 不是安全相对路径：{artifact_name}"), "$.provenance.artifact"));
    }
    let raw_digest = sha256_hex(artifact_text.as_bytes());
    if s(provenance, "artifact_digest") != raw_digest {
        return Err(err("NF-RFL-003", format!("artifact 字节 sha256={raw_digest} 与 provenance.artifact_digest={} 不符（产物被改）", s(provenance, "artifact_digest")), "$.provenance.artifact_digest"));
    }
    let expected_digest = match compare_rule {
        "exact_bytes" => raw_digest.clone(),
        "canonical_json" => match digest_for_rule(artifact_text, compare_rule) {
            Ok(d) => d,
            Err(m) => return Err(err("NF-RFL-007", format!("compare_rule=canonical_json 要求 artifact 是合法 JSON：{m}"), "$.compare_rule")),
        },
        other => return Err(err("NF-RFL-007", format!("未知 compare_rule={other}"), "$.compare_rule")),
    };

    // ---- block document gate
    let doc_schema = s(document, "schema");
    let mut raw: Vec<RawBlock> = Vec::new();
    let document_id: String;
    let artifact_kind: &str;
    if doc_schema == "nf-sdir/1" {
        artifact_kind = "nf-sdir";
        let rep = crate::sdir::validate_sdir_value(document);
        if rep.has_error() {
            return Err(err("NF-RFL-002", format!("块文档不是合法的 nf-sdir/1：{}", first_error_message(&rep.to_value())), "$.document"));
        }
        let src_sha = document.pointer("/sources/0/bytes_sha").and_then(Value::as_str).unwrap_or("");
        if src_sha != raw_digest {
            return Err(err("NF-RFL-003", format!("块文档 source.bytes_sha={src_sha} 与 artifact 字节摘要 {raw_digest} 不符（块不是这份产出的）"), "$.document.sources[0].bytes_sha"));
        }
        let dg = digest_value(document)?;
        document_id = format!("doc-{}", &dg[..12]);
        if let Some(root) = document.get("blocks").and_then(Value::as_array).and_then(|a| a.first()) {
            walk_sdir(root, &mut raw);
        }
    } else if doc_schema == "nf-iade-document/1" {
        artifact_kind = "iade-doc";
        if let Some(first) = validate("nf-iade-document", document).first() {
            return Err(err("NF-RFL-002", format!("iade 文档不合法：{} @ {}", first.message, first.path), &first.path));
        }
        let did = s(document, "id").to_string();
        if s(document, "text_digest") != raw_digest {
            return Err(err("NF-RFL-003", format!("iade 文档 text_digest={} 与 artifact 字节摘要 {raw_digest} 不符", s(document, "text_digest")), "$.document.text_digest"));
        }
        let blocks = iade_blocks.ok_or_else(|| err("NF-RFL-002", "iade-doc 源缺少 blocks（iade-open 的 blocks）", "$.iade_blocks"))?;
        if blocks.is_empty() {
            return Err(err("NF-RFL-002", "iade-doc 源 blocks 为空", "$.iade_blocks"));
        }
        let mut rows: Vec<(u64, RawBlock)> = Vec::new();
        for (i, b) in blocks.iter().enumerate() {
            if let Some(first) = validate("nf-iade-block", b).first() {
                return Err(err("NF-RFL-003", format!("iade block[{i}] 不合法：{} @ {}", first.message, first.path), &first.path));
            }
            if s(b, "document_id") != did {
                return Err(err("NF-RFL-003", format!("iade block[{i}].document_id 与文档 id 不符"), &format!("$.iade_blocks[{i}]")));
            }
            let text = s(b, "text");
            if sha256_hex(text.as_bytes()) != s(b, "content_digest") {
                return Err(err("NF-RFL-003", format!("iade block[{i}] content_digest 与 text 不符（块被改）"), &format!("$.iade_blocks[{i}]")));
            }
            if text.trim().is_empty() {
                continue;
            }
            rows.push((
                b.get("ordinal").and_then(Value::as_u64).unwrap_or(i as u64),
                RawBlock {
                    id: s(b, "id").to_string(),
                    ty: s(b, "kind").to_string(),
                    hash: s(b, "content_digest").to_string(),
                    text: text.to_string(),
                },
            ));
        }
        rows.sort_by_key(|x| x.0);
        raw = rows.into_iter().map(|x| x.1).collect();
        document_id = did;
    } else {
        return Err(err("NF-RFL-002", format!("不支持的块文档 schema={doc_schema:?}（只收 nf-sdir/1 或 nf-iade-document/1）"), "$.document.schema"));
    }
    if raw.is_empty() {
        return Err(err("NF-RFL-002", "块文档没有任何非空文本块；无从回槽", "$.document"));
    }
    // ---- anchor block texts to artifact bytes sequentially (UTF-16)
    let units: Vec<u16> = artifact_text.encode_utf16().collect();
    let mut cursor = 0usize;
    let mut blocks: Vec<Value> = Vec::new();
    let mut anchored = 0usize;
    for b in &raw {
        let tb: Vec<u16> = b.text.encode_utf16().collect();
        let mut anchor = Value::Null;
        if !tb.is_empty() && tb.len() <= units.len().saturating_sub(cursor) {
            if let Some(rel) = units[cursor..].windows(tb.len()).position(|w| w == tb.as_slice()) {
                let st = cursor + rel;
                let en = st + tb.len();
                if utf16_slice(artifact_text, st, en).is_some() {
                    anchor = json!({"start": st, "end": en});
                    cursor = en;
                    anchored += 1;
                }
            }
        }
        blocks.push(json!({
            "block_id": b.id,
            "block_type": if b.ty.is_empty() { "block" } else { b.ty.as_str() },
            "block_hash": b.hash,
            "text": b.text,
            "text_digest": sha256_hex(b.text.as_bytes()),
            "anchor": anchor
        }));
    }
    if anchored == 0 {
        return Err(err("NF-RFL-002", "块文本无法按顺序锚定到 artifact 字节（源格式不可按块回槽，不硬切）", "$.document"));
    }
    // 去重 block_id（同 id 出现两次会让覆盖语义含糊）
    let mut seen = BTreeSet::new();
    for b in &blocks {
        let bid = s(b, "block_id").to_string();
        if !seen.insert(bid.clone()) {
            return Err(err("NF-RFL-003", format!("块文档 block_id 重复：{bid}"), "$.document"));
        }
    }
    let mut source = json!({
        "order_ref": {"order_id": oid, "revision": rev, "canonical_digest": order_digest},
        "run_ref": {"run_id": run_id, "revision": rev, "run_dir": run_dir},
        "artifact_digest": raw_digest,
        "artifact_kind": artifact_kind,
        "artifact_name": artifact_name,
        "document_id": document_id,
        "provenance_digest": prov_digest_declared,
        "compare_rule": compare_rule,
        "blocks": blocks
    });
    if let Some(pr) = pack_ref {
        if pr.is_object() {
            source["pack_ref"] = pr;
        }
    }
    let _ = expected_digest;
    Ok(source)
}

fn find_block_index(blocks: &[Value], bid: &str) -> Option<usize> {
    blocks.iter().position(|b| s(b, "block_id") == bid)
}

fn resolve_slice(block: &Value, sel: &Value) -> Result<(usize, usize, String), String> {
    let text = s(block, "text");
    let total = utf16_len(text);
    match s(sel, "kind") {
        "block" => {
            if total == 0 {
                Err("空块不能作为选区".to_string())
            } else {
                Ok((0, total, text.to_string()))
            }
        }
        "range" => {
            let start = sel.get("start").and_then(Value::as_u64).ok_or_else(|| "range 缺 start".to_string())? as usize;
            let end = sel.get("end").and_then(Value::as_u64).ok_or_else(|| "range 缺 end".to_string())? as usize;
            if start >= end {
                return Err(format!("空范围（start={start} >= end={end}）"));
            }
            if end > total {
                return Err(format!("范围越界（{start}..{end} > 块长 {total} UTF-16）"));
            }
            let sl = utf16_slice(text, start, end).ok_or_else(|| "范围跨 UTF-16 代理对边界".to_string())?;
            if sl.is_empty() {
                return Err("范围切出空文本".to_string());
            }
            if s(sel, "quote") != sl {
                return Err(format!("quote 与当前块切片不符（当前切片 {sl:?}；re-anchor 失败）"));
            }
            let ps = start.saturating_sub(12);
            let prefix_actual = utf16_slice(text, ps, start).unwrap_or_default();
            if let Some(p) = sel.get("prefix").and_then(Value::as_str) {
                if p != prefix_actual {
                    return Err("prefix 与前文不符（re-anchor 失败）".to_string());
                }
            }
            let se = std::cmp::min(total, end + 12);
            let suffix_actual = utf16_slice(text, end, se).unwrap_or_default();
            if let Some(x) = sel.get("suffix").and_then(Value::as_str) {
                if x != suffix_actual {
                    return Err("suffix 与后文不符（re-anchor 失败）".to_string());
                }
            }
            Ok((start, end, sl))
        }
        other => Err(format!("不支持的 selector.kind={other:?}（只收 block/range；不收页号/数组下标）")),
    }
}

fn normalize_selector(blocks: &[Value], raw: &Value) -> Result<(Value, String, usize, usize, String), CoreError> {
    // raw: 一个 decision（含 selector 或 block_id）或一个 selector 对象
    let sel_in: Value = if raw.get("selector").map(Value::is_object).unwrap_or(false) {
        raw.get("selector").cloned().unwrap_or(Value::Null)
    } else if raw.get("block_id").is_some() {
        raw.clone()
    } else {
        return Err(err("NF-RFL-004", "缺少选区：需要 selector 或 block_id", "$.selector"));
    };
    let bid = s(&sel_in, "block_id").to_string();
    if bid.is_empty() {
        return Err(err("NF-RFL-004", "selector 缺 block_id", "$.selector.block_id"));
    }
    let bi = find_block_index(blocks, &bid)
        .ok_or_else(|| err("NF-RFL-004", format!("源块不存在：{bid}（只能用 source.blocks 的稳定 block_id）"), "$.selector.block_id"))?;
    let block = &blocks[bi];
    let bhash = s(block, "block_hash").to_string();
    let given_hash = s(&sel_in, "block_hash");
    if !given_hash.is_empty() && given_hash != bhash {
        return Err(err("NF-RFL-004", format!("block_hash 与源块 {bid} 不符（选区过期/块被改）"), "$.selector.block_hash"));
    }
    let kind = if s(&sel_in, "kind").is_empty() {
        if sel_in.get("start").is_some() || sel_in.get("end").is_some() { "range" } else { "block" }
    } else {
        s(&sel_in, "kind")
    };
    let text = s(block, "text").to_string();
    let total = utf16_len(&text);
    if kind == "block" {
        let selector = json!({"kind": "block", "block_id": bid, "block_hash": bhash});
        return Ok((selector, bid, 0, total, text));
    }
    if kind != "range" {
        return Err(err("NF-RFL-004", format!("selector.kind={kind:?} 不受支持（只收 block/range）"), "$.selector.kind"));
    }
    let start = sel_in.get("start").and_then(Value::as_u64).ok_or_else(|| err("NF-RFL-004", "range 缺整数 start", "$.selector.start"))? as usize;
    let end = sel_in.get("end").and_then(Value::as_u64).ok_or_else(|| err("NF-RFL-004", "range 缺整数 end", "$.selector.end"))? as usize;
    if start >= end {
        return Err(err("NF-RFL-004", format!("空范围或 start>=end（{start}..{end}）；空选区拒绝"), "$.selector"));
    }
    if end > total {
        return Err(err("NF-RFL-004", format!("范围越界（{start}..{end} > 块长 {total} UTF-16）"), "$.selector.end"));
    }
    let sl = utf16_slice(&text, start, end).ok_or_else(|| err("NF-RFL-004", "范围跨 UTF-16 代理对边界", "$.selector"))?;
    if sl.is_empty() {
        return Err(err("NF-RFL-004", "范围切出空文本（空选区拒绝）", "$.selector"));
    }
    let ps = start.saturating_sub(12);
    let prefix = utf16_slice(&text, ps, start).unwrap_or_default();
    let se = std::cmp::min(total, end + 12);
    let suffix = utf16_slice(&text, end, se).unwrap_or_default();
    if let Some(p) = sel_in.get("prefix").and_then(Value::as_str) {
        if p != prefix {
            return Err(err("NF-RFL-004", "prefix 与前文不符（re-anchor 失败）", "$.selector.prefix"));
        }
    }
    if let Some(x) = sel_in.get("suffix").and_then(Value::as_str) {
        if x != suffix {
            return Err(err("NF-RFL-004", "suffix 与后文不符（re-anchor 失败）", "$.selector.suffix"));
        }
    }
    if let Some(q) = sel_in.get("quote").and_then(Value::as_str) {
        if q != sl {
            return Err(err("NF-RFL-004", format!("quote 与当前块切片不符（期望 {sl:?}）"), "$.selector.quote"));
        }
    }
    let selector = json!({
        "kind": "range", "block_id": bid, "block_hash": bhash,
        "start": start, "end": end, "quote": sl, "prefix": prefix, "suffix": suffix
    });
    Ok((selector, bid, start, end, sl))
}

fn build_decision_payload(
    role: &str,
    dec_in: &Value,
    selector: Value,
    text: &str,
    kept: &[Value],
) -> Result<Value, CoreError> {
    let tdigest = sha256_hex(text.as_bytes());
    let mut out = Map::new();
    out.insert("id".into(), Value::String("map-00".into()));
    out.insert("selector".into(), selector.clone());
    out.insert("role".into(), Value::String(role.to_string()));
    match role {
        "slot" => {
            let sp = dec_in.get("slot").and_then(Value::as_object).cloned().unwrap_or_default();
            let mut slot = Map::new();
            // slot_id：缺省取未用的下一个 SLT-NN
            let sid_given = sp.get("slot_id").and_then(Value::as_str).unwrap_or("").to_string();
            let had_given = !sid_given.is_empty();
            let sid = if sid_given.is_empty() {
                let mut used: BTreeSet<String> = BTreeSet::new();
                for d in kept {
                    if s(d, "role") == "slot" {
                        if let Some(x) = d.pointer("/slot/slot_id").and_then(Value::as_str) {
                            used.insert(x.to_string());
                        }
                    }
                }
                let mut n = 1usize;
                loop {
                    let cand = format!("SLT-{n:02}");
                    if !used.contains(&cand) {
                        break cand;
                    }
                    n += 1;
                    if n > 99999 {
                        return Err(err("NF-RFL-005", "slot 数量超过 SLT-xxxxx 上限", "$.decision.slot"));
                    }
                }
            } else {
                sid_given
            };
            if !is_slot_id(&sid) {
                return Err(err("NF-RFL-005", format!("非法 slot_id={sid:?}（SLT-xx 到 SLT-xxxxx）"), "$.decision.slot.slot_id"));
            }
            if had_given {
                for d in kept {
                    if s(d, "role") == "slot" && d.pointer("/slot/slot_id").and_then(Value::as_str) == Some(sid.as_str()) {
                        return Err(err("NF-RFL-005", format!("slot_id 重复：{sid}（每个 slot 必须唯一）"), "$.decision.slot.slot_id"));
                    }
                }
            }
            slot.insert("slot_id".into(), Value::String(sid.clone()));
            let name = sp.get("name").and_then(Value::as_str).unwrap_or("").trim().to_string();
            if name.is_empty() {
                return Err(err("NF-RFL-005", "slot.name 不能为空（空名拒绝）", "$.decision.slot.name"));
            }
            for d in kept {
                if s(d, "role") == "slot" && d.pointer("/slot/name").and_then(Value::as_str).map(|x| x.trim()) == Some(name.as_str()) {
                    return Err(err("NF-RFL-005", format!("slot.name 重复：{name}（槽位名必须唯一）"), "$.decision.slot.name"));
                }
            }
            slot.insert("name".into(), Value::String(name));
            let kind_raw = sp.get("kind").and_then(Value::as_str).unwrap_or("text");
            let kind = canon_slot_kind(kind_raw)
                .ok_or_else(|| err("NF-RFL-005", format!("非法 slot.kind={kind_raw:?}（text/list/table/code/json）"), "$.decision.slot.kind"))?;
            slot.insert("kind".into(), Value::String(kind.to_string()));
            let required = match sp.get("required") {
                None => true,
                Some(Value::Bool(b)) => *b,
                Some(_) => return Err(err("NF-RFL-005", "slot.required 必须是 bool", "$.decision.slot.required")),
            };
            slot.insert("required".into(), Value::Bool(required));
            let example = sp.get("example").and_then(Value::as_str).unwrap_or("");
            if !example.is_empty() && example != text {
                return Err(err("NF-RFL-005", "slot.example 必须等于原片段文本（example 关系），不能改写原段", "$.decision.slot.example"));
            }
            if text.is_empty() {
                return Err(err("NF-RFL-005", "slot 片段为空", "$.decision.selector"));
            }
            slot.insert("example".into(), Value::String(text.to_string()));
            let constraints = match sp.get("constraints") {
                None => json!([]),
                Some(Value::Array(a)) => {
                    for (i, c) in a.iter().enumerate() {
                        if let Err(m) = constraint_valid(c) {
                            return Err(err("NF-RFL-005", format!("slot.constraints[{i}] 不合法：{m}"), &format!("$.decision.slot.constraints[{i}]")));
                        }
                    }
                    Value::Array(a.clone())
                }
                Some(_) => return Err(err("NF-RFL-005", "slot.constraints 必须是数组", "$.decision.slot.constraints")),
            };
            slot.insert("constraints".into(), constraints);
            if let Some(b) = sp.get("budget") {
                let mc = b.get("max_chars").and_then(Value::as_u64).unwrap_or(0);
                if mc < 1 {
                    return Err(err("NF-RFL-005", "slot.budget.max_chars 必须是正整数", "$.decision.slot.budget.max_chars"));
                }
                if let Some(mt) = b.get("max_tokens") {
                    if mt.as_u64().map(|n| n >= 1).unwrap_or(false) == false {
                        return Err(err("NF-RFL-005", "slot.budget.max_tokens 必须是正整数", "$.decision.slot.budget.max_tokens"));
                    }
                }
                slot.insert("budget".into(), b.clone());
            }
            if let Some(l) = sp.get("label").and_then(Value::as_str) {
                slot.insert("label".into(), Value::String(l.to_string()));
            }
            if let Some(al) = sp.get("alt_labels").and_then(Value::as_array) {
                if al.iter().any(|x| !x.is_string() || x.as_str().map(|z| z.is_empty()).unwrap_or(true)) {
                    return Err(err("NF-RFL-005", "slot.alt_labels 必须是非空字符串数组", "$.decision.slot.alt_labels"));
                }
                slot.insert("alt_labels".into(), Value::Array(al.clone()));
            }
            out.insert("slot".into(), Value::Object(slot));
        }
        "fixed" => {
            if let Some(given) = dec_in.pointer("/fixed/sha256").and_then(Value::as_str) {
                if !given.is_empty() && given != tdigest {
                    return Err(err("NF-RFL-005", format!("fixed.sha256 必须等于原片段文本摘要 {tdigest}（fixed 保持原文）"), "$.decision.fixed.sha256"));
                }
            }
            out.insert("fixed".into(), json!({"sha256": tdigest}));
        }
        "asset" => {
            let ap = dec_in.get("asset").and_then(Value::as_object).cloned().unwrap_or_default();
            let size = text.len() as u64;
            let aid = asset_id_for(&tdigest);
            if let Some(g) = ap.get("digest").and_then(Value::as_str) {
                if !g.is_empty() && g != tdigest {
                    return Err(err("NF-RFL-005", format!("asset.digest 必须等于实际内容 sha256 {tdigest}"), "$.decision.asset.digest"));
                }
            }
            if let Some(g) = ap.get("size").and_then(Value::as_u64) {
                if g != size {
                    return Err(err("NF-RFL-005", format!("asset.size 必须等于实际内容字节数 {size}"), "$.decision.asset.size"));
                }
            }
            if let Some(g) = ap.get("id").and_then(Value::as_str) {
                if !g.is_empty() && g != aid {
                    return Err(err("NF-RFL-005", format!("asset.id 必须按内容摘要去重为 {aid}（同 digest 同 id）"), "$.decision.asset.id"));
                }
            }
            let kind_raw = ap.get("kind").and_then(Value::as_str).unwrap_or("text");
            let kind = canon_asset_kind(kind_raw)
                .ok_or_else(|| err("NF-RFL-005", format!("非法 asset.kind={kind_raw:?}（text/file/image/fragment/quote）"), "$.decision.asset.kind"))?;
            let mut name = ap.get("name").and_then(Value::as_str).unwrap_or("").trim().to_string();
            if name.is_empty() {
                name = text.trim().chars().take(24).collect::<String>();
            }
            if name.is_empty() {
                return Err(err("NF-RFL-005", "asset.name 不能为空", "$.decision.asset.name"));
            }
            let license = match ap.get("license") {
                None => String::new(),
                Some(Value::String(x)) => x.clone(),
                Some(_) => return Err(err("NF-RFL-005", "asset.license 必须是字符串（可空但必须显式）", "$.decision.asset.license")),
            };
            let source_label = match ap.get("source_label") {
                None => String::new(),
                Some(Value::String(x)) => x.clone(),
                Some(_) => return Err(err("NF-RFL-005", "asset.source_label 必须是字符串（可空但必须显式）", "$.decision.asset.source_label")),
            };
            let mut asset = Map::new();
            asset.insert("id".into(), Value::String(aid));
            asset.insert("kind".into(), Value::String(kind.to_string()));
            asset.insert("name".into(), Value::String(name));
            asset.insert("digest".into(), Value::String(tdigest.clone()));
            asset.insert("size".into(), json!(size));
            asset.insert("license".into(), Value::String(license));
            asset.insert("source_label".into(), Value::String(source_label));
            if let Some(m) = ap.get("mime").and_then(Value::as_str) {
                asset.insert("mime".into(), Value::String(m.to_string()));
            }
            if let Some(t) = ap.get("tags").and_then(Value::as_array) {
                if t.iter().any(|x| !x.is_string() || x.as_str().map(|z| z.is_empty()).unwrap_or(true)) {
                    return Err(err("NF-RFL-005", "asset.tags 必须是非空字符串数组", "$.decision.asset.tags"));
                }
                asset.insert("tags".into(), Value::Array(t.clone()));
            }
            out.insert("asset".into(), Value::Object(asset));
        }
        "rule" => {
            let rp = dec_in.get("rule").and_then(Value::as_object).cloned().unwrap_or_default();
            let text_given = rp.get("text").and_then(Value::as_str).unwrap_or("");
            if !text_given.is_empty() && text_given != text {
                return Err(err("NF-RFL-005", "rule.text 必须等于原片段文本（规则要有原句）", "$.decision.rule.text"));
            }
            let applies = rp.get("applies_to").and_then(Value::as_str).unwrap_or("").to_string();
            if applies.is_empty() {
                return Err(err("NF-RFL-005", "rule.applies_to 必填（SLT-xx 或 *）", "$.decision.rule.applies_to"));
            }
            if !(is_slot_id(&applies) || applies == "*") {
                return Err(err("NF-RFL-005", format!("rule.applies_to={applies:?} 非法（SLT-xx 或 *）"), "$.decision.rule.applies_to"));
            }
            let landing = rp.get("landing").and_then(Value::as_str).unwrap_or("").to_string();
            if !["slot_constraint", "slot_acceptance", "spec_acceptance"].contains(&landing.as_str()) {
                return Err(err("NF-RFL-005", format!("rule.landing={landing:?} 非法（slot_constraint/slot_acceptance/spec_acceptance）"), "$.decision.rule.landing"));
            }
            if (landing == "slot_constraint" || landing == "slot_acceptance") && !is_slot_id(&applies) {
                return Err(err("NF-RFL-005", format!("landing={landing} 需要 applies_to 指向具体 SLT-xx 槽位"), "$.decision.rule.applies_to"));
            }
            let severity = rp.get("severity").and_then(Value::as_str).unwrap_or("error").to_string();
            if !["error", "warn"].contains(&severity.as_str()) {
                return Err(err("NF-RFL-005", "rule.severity 只收 error/warn", "$.decision.rule.severity"));
            }
            let mut rule = Map::new();
            rule.insert("text".into(), Value::String(text.to_string()));
            rule.insert("applies_to".into(), Value::String(applies));
            rule.insert("landing".into(), Value::String(landing.clone()));
            rule.insert("severity".into(), Value::String(severity));
            if landing == "slot_constraint" {
                let c = rp.get("constraint").ok_or_else(|| err("NF-RFL-005", "landing=slot_constraint 需要可验的 constraint {op,value}", "$.decision.rule.constraint"))?;
                if let Err(m) = constraint_valid(c) {
                    return Err(err("NF-RFL-005", format!("rule.constraint 不合法：{m}"), "$.decision.rule.constraint"));
                }
                rule.insert("constraint".into(), c.clone());
            } else if rp.get("constraint").is_some() {
                return Err(err("NF-RFL-005", format!("landing={landing} 不接受 constraint（无落点/落点不符）"), "$.decision.rule.constraint"));
            }
            out.insert("rule".into(), Value::Object(rule));
        }
        "omit" => {
            let reason = dec_in.get("reason").and_then(Value::as_str).unwrap_or("").trim().to_string();
            if reason.is_empty() {
                return Err(err("NF-RFL-005", "omit 必须带非空 reason（丢弃也要有原因）", "$.decision.reason"));
            }
            out.insert("reason".into(), Value::String(reason));
        }
        _ => return Err(err("NF-RFL-005", "非法 role", "$.decision.role")),
    }
    Ok(Value::Object(out))
}

pub fn reflow_decide(req: &Value) -> OpOutcome {
    let mut r = req_value(req, "reflow")?.clone();
    if let Some(first) = validate(REFLOW_SCHEMA, &r).first() {
        return Err(CoreError::new("NF-E-002").with_message(format!("reflow 不满足 nf-recipe-reflow/1：{} @ {}", first.message, first.path)));
    }
    let mode = req.get("mode").and_then(Value::as_str).unwrap_or("replace");
    if mode != "replace" && mode != "append" {
        return Err(usage("mode 只收 replace / append"));
    }
    let source = r.get("source").cloned().unwrap_or(Value::Null);
    let blocks: Vec<Value> = arr(&source, "blocks").to_vec();
    let mut decisions: Vec<Value> = r.get("decisions").and_then(Value::as_array).cloned().unwrap_or_default();
    if let Some(rb) = req.get("remove_block").and_then(Value::as_str) {
        if rb.is_empty() {
            return Err(usage("remove_block 不能为空"));
        }
        decisions.retain(|d| s(d.get("selector").unwrap_or(&Value::Null), "block_id") != rb);
    }
    if let Some(dec_in) = req.get("decision").filter(|v| v.is_object()) {
        let raw_role = s(dec_in, "role");
        let role = canon_role(raw_role).ok_or_else(|| {
            err("NF-RFL-005", format!("非法 role={raw_role:?}（受控角色：slot/fixed/asset/rule/omit；同义 variable/constant/reuse/constraint/discard 会归一）"), "$.decision.role")
        })?;
        let (selector, bid, start, end, text) = normalize_selector(&blocks, dec_in)?;
        let mut kept: Vec<Value> = Vec::new();
        for d in &decisions {
            let sel = d.get("selector").cloned().unwrap_or(Value::Null);
            if s(&sel, "block_id") != bid {
                kept.push(d.clone());
                continue;
            }
            if mode == "append" {
                let same = find_block_index(&blocks, &bid)
                    .and_then(|bi| resolve_slice(&blocks[bi], &sel).ok())
                    .map(|(a, b, _)| a == start && b == end)
                    .unwrap_or(false);
                if !same {
                    kept.push(d.clone());
                }
            }
            // replace：丢掉该块全部旧决定
        }
        let newd = build_decision_payload(role, dec_in, selector, &text, &kept)?;
        kept.push(newd);
        decisions = kept;
    }
    // 按源块阅读顺序 + 段内偏移规范化排序，并重编 map-NN
    let blocks_ref = &blocks;
    decisions.sort_by_key(|d| {
        let sel = d.get("selector").cloned().unwrap_or(Value::Null);
        let bid = s(&sel, "block_id").to_string();
        let bi = find_block_index(blocks_ref, &bid).unwrap_or(usize::MAX);
        let (st, en) = find_block_index(blocks_ref, &bid)
            .and_then(|i| resolve_slice(&blocks_ref[i], &sel).ok())
            .map(|(a, b, _)| (a, b))
            .unwrap_or((0, 0));
        (bi, st, en, s(d, "role").to_string())
    });
    for (i, d) in decisions.iter_mut().enumerate() {
        let mid = if i + 1 < 100 { format!("map-{:02}", i + 1) } else { format!("map-{}", i + 1) };
        if let Some(m) = d.as_object_mut() {
            m.insert("id".into(), Value::String(mid));
        }
    }
    let decisions_val = Value::Array(decisions);
    let target = compute_target(&source, &decisions_val)?;
    let mut replay = r.get("replay").cloned().unwrap_or(Value::Null);
    replay["compare_rule"] = json!(s(&source, "compare_rule"));
    replay["expected_digest"] = r.pointer("/replay/expected_digest").cloned().unwrap_or(json!("0".repeat(64)));
    replay["actual_digest"] = Value::Null;
    replay["matched"] = json!(false);
    replay["inputs"] = json!(replay_inputs_from_decisions(&decisions_val));
    replay["replay_ref"] = Value::Null;
    r["decisions"] = decisions_val;
    r["target"] = target;
    r["replay"] = replay;
    r["state"] = json!("draft");
    let d = compute_reflow_digest(&r)?;
    r["reflow_digest"] = json!(d);
    if let Some(first) = validate(REFLOW_SCHEMA, &r).first() {
        return Err(err("NF-RFL-012", format!("reflow-decide 输出未过 nf-recipe-reflow/1：{} @ {}", first.message, first.path), &first.path));
    }
    Ok((0, r))
}

pub fn reflow_select(req: &Value) -> OpOutcome {
    let blocks = req.get("blocks").and_then(Value::as_array).cloned().unwrap_or_default();
    if blocks.is_empty() {
        return Err(usage("reflow-select 需要 blocks:[source_block]"));
    }
    let selector_in = req.get("selector").filter(|v| v.is_object()).cloned().unwrap_or_else(|| {
        let mut m = Map::new();
        if let Some(b) = req.get("block_id") { m.insert("block_id".into(), b.clone()); }
        if let Some(st) = req.get("start") { m.insert("start".into(), st.clone()); }
        if let Some(en) = req.get("end") { m.insert("end".into(), en.clone()); }
        Value::Object(m)
    });
    let (selector, bid, start, end, text) = normalize_selector(&blocks, &selector_in)?;
    let bi = find_block_index(&blocks, &bid).unwrap_or(0);
    let block = &blocks[bi];
    let out = json!({
        "schema": "nf-reflow-selection/1",
        "ok": true,
        "block_id": bid,
        "block_type": s(block, "block_type"),
        "block_hash": s(block, "block_hash"),
        "selector": selector,
        "offset_encoding": "utf-16",
        "start": start,
        "end": end,
        "text": text,
        "text_digest": sha256_hex(text.as_bytes()),
        "reanchored": selector.get("kind").and_then(Value::as_str) == Some("range")
    });
    Ok((0, out))
}

struct Analysis {
    issues: Vec<Value>,
    coverage: Value,
    counts: [usize; 5],
}

fn analyze(reflow: &Value) -> Analysis {
    let source = reflow.get("source").cloned().unwrap_or(Value::Null);
    let blocks: Vec<Value> = arr(&source, "blocks").to_vec();
    let decisions: Vec<Value> = reflow.get("decisions").and_then(Value::as_array).cloned().unwrap_or_default();
    let mut issues: Vec<Value> = Vec::new();
    let mut intervals: BTreeMap<String, Vec<(usize, usize)>> = BTreeMap::new();
    let mut slots: BTreeMap<String, Value> = BTreeMap::new();
    let mut slot_names: BTreeMap<String, String> = BTreeMap::new();
    let mut rules: Vec<(usize, Value, String)> = Vec::new();
    let mut counts = [0usize; 5];

    for (i, d) in decisions.iter().enumerate() {
        let did = s(d, "id").to_string();
        let role = s(d, "role").to_string();
        let dpath = format!("$.decisions[{i}]");
        let sel = d.get("selector").cloned().unwrap_or(Value::Null);
        let bid = s(&sel, "block_id").to_string();
        let bi = match find_block_index(&blocks, &bid) {
            Some(x) => x,
            None => {
                issues.push(issue("NF-RFL-004", &format!("{dpath}.selector.block_id"), format!("决定 {did} 引用了不存在的源块 {bid}"), fix_of("NF-RFL-004")));
                continue;
            }
        };
        let block = &blocks[bi];
        if s(&sel, "block_hash") != s(block, "block_hash") {
            issues.push(issue("NF-RFL-004", &format!("{dpath}.selector.block_hash"), format!("决定 {did} 的 block_hash 与源块 {bid} 不符（源变了/选区过期）"), fix_of("NF-RFL-004")));
            continue;
        }
        let (start, end, text) = match resolve_slice(block, &sel) {
            Ok(x) => x,
            Err(m) => {
                issues.push(issue("NF-RFL-004", &format!("{dpath}.selector"), format!("决定 {did} 选区不合法：{m}"), fix_of("NF-RFL-004")));
                continue;
            }
        };
        intervals.entry(bid.clone()).or_default().push((start, end));
        let tdigest = sha256_hex(text.as_bytes());
        match role.as_str() {
            "slot" => {
                counts[0] += 1;
                let sp = d.get("slot").cloned().unwrap_or(Value::Null);
                let sid = s(&sp, "slot_id").to_string();
                let name = s(&sp, "name").trim().to_string();
                if !is_slot_id(&sid) {
                    issues.push(issue("NF-RFL-005", &format!("{dpath}.slot.slot_id"), format!("slot_id={sid:?} 非法（SLT-xx 到 SLT-xxxxx）"), fix_of("NF-RFL-005")));
                }
                if name.is_empty() {
                    issues.push(issue("NF-RFL-005", &format!("{dpath}.slot.name"), "slot.name 为空（空名拒绝）", fix_of("NF-RFL-005")));
                }
                if slots.contains_key(&sid) {
                    issues.push(issue("NF-RFL-005", &format!("{dpath}.slot.slot_id"), format!("slot_id 重复：{sid}（每个 slot 必须唯一）"), fix_of("NF-RFL-005")));
                } else if slot_names.contains_key(&name) {
                    issues.push(issue("NF-RFL-005", &format!("{dpath}.slot.name"), format!("slot.name 重复：{name}"), fix_of("NF-RFL-005")));
                } else if !name.is_empty() {
                    slot_names.insert(name.clone(), sid.clone());
                    slots.insert(sid.clone(), sp.clone());
                }
                let kind = s(&sp, "kind");
                if !["text", "list", "table", "code", "json"].contains(&kind) {
                    issues.push(issue("NF-RFL-005", &format!("{dpath}.slot.kind"), format!("slot.kind={kind:?} 非法"), fix_of("NF-RFL-005")));
                }
                if !sp.get("required").map(Value::is_boolean).unwrap_or(false) {
                    issues.push(issue("NF-RFL-005", &format!("{dpath}.slot.required"), "slot.required 必须是 bool", fix_of("NF-RFL-005")));
                }
                if s(&sp, "example") != text {
                    issues.push(issue("NF-RFL-005", &format!("{dpath}.slot.example"), format!("slot {sid} 的 example 必须等于原片段文本（example 关系被破坏）"), fix_of("NF-RFL-005")));
                }
                match sp.get("constraints").and_then(Value::as_array) {
                    Some(cs) => {
                        for (j, c) in cs.iter().enumerate() {
                            if let Err(m) = constraint_valid(c) {
                                issues.push(issue("NF-RFL-005", &format!("{dpath}.slot.constraints[{j}]"), format!("slot {sid} 约束不合法：{m}"), fix_of("NF-RFL-005")));
                            }
                        }
                    }
                    None => issues.push(issue("NF-RFL-005", &format!("{dpath}.slot.constraints"), "slot.constraints 必须是数组", fix_of("NF-RFL-005"))),
                }
                if let Some(b) = sp.get("budget") {
                    let mc = b.get("max_chars").and_then(Value::as_u64).unwrap_or(0);
                    if mc < 1 {
                        issues.push(issue("NF-RFL-005", &format!("{dpath}.slot.budget.max_chars"), "slot.budget.max_chars 必须是正整数", fix_of("NF-RFL-005")));
                    }
                    if let Some(mt) = b.get("max_tokens") {
                        if mt.as_u64().map(|n| n >= 1).unwrap_or(false) == false {
                            issues.push(issue("NF-RFL-005", &format!("{dpath}.slot.budget.max_tokens"), "slot.budget.max_tokens 必须是正整数", fix_of("NF-RFL-005")));
                        }
                    }
                }
            }
            "fixed" => {
                counts[1] += 1;
                let got = d.pointer("/fixed/sha256").and_then(Value::as_str).unwrap_or("");
                if got != tdigest {
                    issues.push(issue("NF-RFL-005", &format!("{dpath}.fixed.sha256"), format!("fixed 段 {did} 的 sha256 与源片段原文不符（fixed 必须原文不改写）"), fix_of("NF-RFL-005")));
                }
            }
            "asset" => {
                counts[2] += 1;
                let ap = d.get("asset").cloned().unwrap_or(Value::Null);
                if s(&ap, "digest") != tdigest {
                    issues.push(issue("NF-RFL-005", &format!("{dpath}.asset.digest"), format!("asset.digest 必须等于实际内容 sha256 {tdigest}"), fix_of("NF-RFL-005")));
                }
                if ap.get("size").and_then(Value::as_u64) != Some(text.len() as u64) {
                    issues.push(issue("NF-RFL-005", &format!("{dpath}.asset.size"), format!("asset.size 必须等于实际内容字节数 {}", text.len()), fix_of("NF-RFL-005")));
                }
                if s(&ap, "id") != asset_id_for(&tdigest) {
                    issues.push(issue("NF-RFL-005", &format!("{dpath}.asset.id"), format!("asset.id 必须按 digest 去重为 {}", asset_id_for(&tdigest)), fix_of("NF-RFL-005")));
                }
                if !["text", "file", "image", "fragment", "quote"].contains(&s(&ap, "kind")) {
                    issues.push(issue("NF-RFL-005", &format!("{dpath}.asset.kind"), format!("asset.kind={:?} 非法", s(&ap, "kind")), fix_of("NF-RFL-005")));
                }
                if s(&ap, "name").trim().is_empty() {
                    issues.push(issue("NF-RFL-005", &format!("{dpath}.asset.name"), "asset.name 不能为空", fix_of("NF-RFL-005")));
                }
                if !ap.get("license").map(Value::is_string).unwrap_or(false) {
                    issues.push(issue("NF-RFL-005", &format!("{dpath}.asset.license"), "asset.license 必须显式给出字符串（可空）", fix_of("NF-RFL-005")));
                }
                if !ap.get("source_label").map(Value::is_string).unwrap_or(false) {
                    issues.push(issue("NF-RFL-005", &format!("{dpath}.asset.source_label"), "asset.source_label 必须显式给出字符串（可空）", fix_of("NF-RFL-005")));
                }
                if let Some(tags) = ap.get("tags") {
                    let ok = tags.as_array().map(|a| a.iter().all(|x| x.as_str().map(|z| !z.is_empty()).unwrap_or(false))).unwrap_or(false);
                    if !ok {
                        issues.push(issue("NF-RFL-005", &format!("{dpath}.asset.tags"), "asset.tags 必须是非空字符串数组", fix_of("NF-RFL-005")));
                    }
                }
            }
            "rule" => {
                counts[3] += 1;
                rules.push((i, d.get("rule").cloned().unwrap_or(Value::Null), text.clone()));
            }
            "omit" => {
                counts[4] += 1;
                if s(d, "reason").trim().is_empty() {
                    issues.push(issue("NF-RFL-005", &format!("{dpath}.reason"), "omit 必须带非空 reason（丢弃也要有原因）", fix_of("NF-RFL-005")));
                }
            }
            other => {
                issues.push(issue("NF-RFL-005", &format!("{dpath}.role"), format!("非法 role={other:?}（slot/fixed/asset/rule/omit）"), fix_of("NF-RFL-005")));
            }
        }
    }

    // ---- rules second pass (需要先收集 slots)
    for (i, rule, text) in &rules {
        let rp = format!("$.decisions[{i}].rule");
        if s(rule, "text") != text.as_str() {
            issues.push(issue("NF-RFL-005", &format!("{rp}.text"), "rule.text 必须等于原片段文本（规则要有原句）", fix_of("NF-RFL-005")));
        }
        let applies = s(rule, "applies_to");
        let landing = s(rule, "landing");
        if !(is_slot_id(applies) || applies == "*") {
            issues.push(issue("NF-RFL-005", &format!("{rp}.applies_to"), format!("rule.applies_to={applies:?} 非法（SLT-xx 或 *）"), fix_of("NF-RFL-005")));
        }
        if !["slot_constraint", "slot_acceptance", "spec_acceptance"].contains(&landing) {
            issues.push(issue("NF-RFL-005", &format!("{rp}.landing"), format!("rule.landing={landing:?} 非法（无落点）"), fix_of("NF-RFL-005")));
        }
        if (landing == "slot_constraint" || landing == "slot_acceptance") && !slots.contains_key(applies) {
            issues.push(issue("NF-RFL-005", &format!("{rp}.applies_to"), format!("rule 的适用范围 {applies} 不是已定义的 slot"), fix_of("NF-RFL-005")));
        }
        if applies != "*" && !slots.contains_key(applies) {
            issues.push(issue("NF-RFL-005", &format!("{rp}.applies_to"), format!("rule 引用了不存在的 slot {applies}"), fix_of("NF-RFL-005")));
        }
        if landing == "slot_constraint" {
            match rule.get("constraint") {
                Some(c) => {
                    if let Err(m) = constraint_valid(c) {
                        issues.push(issue("NF-RFL-005", &format!("{rp}.constraint"), format!("rule.constraint 不合法（规则不能落空）：{m}"), fix_of("NF-RFL-005")));
                    }
                }
                None => issues.push(issue("NF-RFL-005", &format!("{rp}.constraint"), "landing=slot_constraint 需要可验的 constraint {op,value}（无落点拒绝）", fix_of("NF-RFL-005"))),
            }
        } else if rule.get("constraint").is_some() {
            issues.push(issue("NF-RFL-005", &format!("{rp}.constraint"), format!("landing={landing} 不接受 constraint（落点不符）"), fix_of("NF-RFL-005")));
        }
        if !["error", "warn"].contains(&s(rule, "severity")) {
            issues.push(issue("NF-RFL-005", &format!("{rp}.severity"), "rule.severity 只收 error/warn", fix_of("NF-RFL-005")));
        }
    }
    // ---- coverage: 每块恰好一次决定；range 必须首尾相接覆盖整块
    let mut missing: Vec<String> = Vec::new();
    let mut overlap: Vec<String> = Vec::new();
    let mut covered = 0usize;
    for b in &blocks {
        let bid = s(b, "block_id").to_string();
        let blen = utf16_len(s(b, "text"));
        match intervals.get(&bid) {
            None => missing.push(bid),
            Some(iv) => {
                let mut v = iv.clone();
                v.sort_by_key(|x| (x.0, x.1));
                let mut pos = 0usize;
                let mut bad_overlap = false;
                let mut gap = false;
                for (st, en) in v {
                    if st < pos {
                        bad_overlap = true;
                        break;
                    }
                    if st > pos {
                        gap = true;
                        break;
                    }
                    pos = en;
                }
                if bad_overlap {
                    overlap.push(bid);
                } else if gap || pos != blen {
                    missing.push(bid);
                } else {
                    covered += 1;
                }
            }
        }
    }
    if !missing.is_empty() || !overlap.is_empty() {
        issues.push(issue(
            "NF-RFL-006",
            "$.decisions",
            format!("决定集合未恰好覆盖全部源块：未覆盖/未分区 [{}]；重叠/重复 [{}]", missing.join(","), overlap.join(",")),
            fix_of("NF-RFL-006"),
        ));
    }

    if counts[0] == 0 && missing.is_empty() && overlap.is_empty() {
        issues.push(issue("NF-RFL-005", "$.decisions", "至少需要一个 role=slot 的决定（nf-md-spec 要求 slots 非空；全 fixed/omit 不能生成做法）", fix_of("NF-RFL-005")));
    }
    if counts[3] > 99 {
        issues.push(issue("NF-RFL-005", "$.decisions", format!("rule 数量 {} 超过 acceptance id A-NN 上限 99", counts[3]), fix_of("NF-RFL-005")));
    }

    // ---- target 必须与当前 source/decisions 一致（防手改目标）
    if let Ok(target_now) = compute_target(&source, &Value::Array(decisions.clone())) {
        if digest_value(&target_now).unwrap_or_default() != digest_value(&reflow["target"]).unwrap_or_default() {
            issues.push(issue("NF-RFL-005", "$.target", "target 与当前 source/decisions 不一致（请重新 decide 重算）", fix_of("NF-RFL-005")));
        }
    }

    Analysis {
        issues,
        coverage: json!({
            "total_blocks": blocks.len(),
            "covered": covered,
            "missing": missing,
            "duplicate": overlap.clone(),
            "overlap": overlap
        }),
        counts,
    }
}

fn build_derived_template(reflow: &Value, artifact_text: &str) -> Result<String, Vec<Value>> {
    let source = reflow.get("source").cloned().unwrap_or(Value::Null);
    let blocks: Vec<Value> = arr(&source, "blocks").to_vec();
    let decisions: Vec<Value> = reflow.get("decisions").and_then(Value::as_array).cloned().unwrap_or_default();
    let mut spans: Vec<(usize, usize, String)> = Vec::new();
    let mut issues: Vec<Value> = Vec::new();
    let total = utf16_len(artifact_text);
    for (i, d) in decisions.iter().enumerate() {
        let role = s(d, "role");
        if role != "slot" && role != "omit" {
            continue;
        }
        let sel = d.get("selector").cloned().unwrap_or(Value::Null);
        let bid = s(&sel, "block_id").to_string();
        let bi = match find_block_index(&blocks, &bid) {
            Some(x) => x,
            None => continue,
        };
        let block = &blocks[bi];
        let anchor = match block.get("anchor").filter(|a| a.is_object()) {
            Some(a) => a,
            None => {
                if role == "slot" {
                    issues.push(issue("NF-RFL-004", &format!("$.decisions[{i}].selector"), format!("slot 决定落在未锚定到 artifact 字节的块 {bid} 上，不能作为可变槽位"), fix_of("NF-RFL-004")));
                }
                continue;
            }
        };
        let astart = anchor.get("start").and_then(Value::as_u64).unwrap_or(0) as usize;
        let (ss, ee, _) = match resolve_slice(block, &sel) {
            Ok(x) => x,
            Err(m) => {
                issues.push(issue("NF-RFL-004", &format!("$.decisions[{i}].selector"), m, fix_of("NF-RFL-004")));
                continue;
            }
        };
        let st = astart + ss;
        let en = astart + ee;
        if st > en || en > total {
            issues.push(issue("NF-RFL-004", &format!("$.decisions[{i}].selector"), "选区映射到 artifact 后越界", fix_of("NF-RFL-004")));
            continue;
        }
        let repl = if role == "slot" {
            format!("{{{{{}}}}}", s(d.get("slot").unwrap_or(&Value::Null), "slot_id"))
        } else {
            String::new()
        };
        spans.push((st, en, repl));
    }
    if !issues.is_empty() {
        return Err(issues);
    }
    spans.sort_by_key(|x| (x.0, x.1));
    let mut out = String::new();
    let mut pos = 0usize;
    for (st, en, repl) in spans {
        if st < pos {
            return Err(vec![issue("NF-RFL-006", "$.decisions", "模板替换区间重叠（同一块被多个决定覆盖）", fix_of("NF-RFL-006"))]);
        }
        if st > en {
            return Err(vec![issue("NF-RFL-004", "$.decisions", "选区起止颠倒", fix_of("NF-RFL-004"))]);
        }
        match utf16_slice(artifact_text, pos, st) {
            Some(x) => out.push_str(&x),
            None => return Err(vec![issue("NF-RFL-004", "$.decisions", "选区落在 UTF-16 代理对中间", fix_of("NF-RFL-004"))]),
        }
        out.push_str(&repl);
        pos = en;
    }
    match utf16_slice(artifact_text, pos, total) {
        Some(x) => out.push_str(&x),
        None => return Err(vec![issue("NF-RFL-004", "$.decisions", "模板尾段不是合法 UTF-16 边界", fix_of("NF-RFL-004"))]),
    }
    Ok(out)
}

fn render_replay(template: &str, inputs: &BTreeMap<String, String>) -> Result<String, String> {
    let mut out = String::new();
    let mut rest = template;
    while let Some(i) = rest.find("{{") {
        out.push_str(&rest[..i]);
        let after = &rest[i + 2..];
        if let Some(j) = after.find("}}") {
            let key = &after[..j];
            if is_slot_id(key) {
                match inputs.get(key) {
                    Some(v) => {
                        out.push_str(v);
                        rest = &after[j + 2..];
                        continue;
                    }
                    None => return Err(format!("回放缺少槽位输入 {key}")),
                }
            }
        }
        out.push_str("{{");
        rest = after;
    }
    out.push_str(rest);
    Ok(out)
}

fn replay_ref_of(expected: &str, actual: &str) -> String {
    let h = sha256_hex(format!("{expected}:{actual}").as_bytes());
    format!("replay_{}", &h[..16])
}

struct Artifacts {
    spec: Value,
    graph: Value,
    template_doc: Value,
    recipe: Value,
    template_files: BTreeMap<String, Vec<u8>>,
    asset_docs: BTreeMap<String, Value>,
    asset_contents: BTreeMap<String, Vec<u8>>,
    examples: Value,
    rule_entries: Vec<Value>,
    template_tree: String,
}

fn cbytes(v: &Value) -> Result<Vec<u8>, CoreError> {
    canonical_bytes(v)
}

fn build_artifacts(reflow: &Value, order: &Value, template_text: &str) -> Result<Artifacts, CoreError> {
    let source = reflow.get("source").cloned().unwrap_or(Value::Null);
    let blocks: Vec<Value> = arr(&source, "blocks").to_vec();
    let decisions: Vec<Value> = reflow.get("decisions").and_then(Value::as_array).cloned().unwrap_or_default();
    let target = reflow.get("target").cloned().unwrap_or(Value::Null);
    let replay = reflow.get("replay").cloned().unwrap_or(Value::Null);
    let reflow_id = s(reflow, "id").to_string();
    let reflow_digest = s(reflow, "reflow_digest").to_string();
    let title = s(order, "title").to_string();
    let order_ref = source.get("order_ref").cloned().unwrap_or(Value::Null);
    let run_ref = source.get("run_ref").cloned().unwrap_or(Value::Null);
    let artifact_digest = s(&source, "artifact_digest").to_string();
    let prov_digest = s(&source, "provenance_digest").to_string();
    let derived_base = json!({
        "reflow_id": reflow_id,
        "reflow_digest": reflow_digest,
        "order_id": s(&order_ref, "order_id"),
        "order_revision": order_ref.get("revision").cloned().unwrap_or(json!(1)),
        "run_id": s(&run_ref, "run_id"),
        "artifact_digest": artifact_digest,
        "provenance_digest": prov_digest
    });

    // ---- rules → acceptance entries (A-01..)
    let mut rule_entries: Vec<Value> = Vec::new();
    let mut rule_meta: Vec<Value> = Vec::new();
    let mut slot_accept: BTreeMap<String, Vec<String>> = BTreeMap::new();
    let mut slot_rule_constraints: BTreeMap<String, Vec<Value>> = BTreeMap::new();
    let mut rn = 0usize;
    for d in &decisions {
        if s(d, "role") != "rule" {
            continue;
        }
        rn += 1;
        let aid = format!("A-{rn:02}");
        let r = d.get("rule").cloned().unwrap_or(Value::Null);
        let applies = s(&r, "applies_to").to_string();
        let landing = s(&r, "landing").to_string();
        let sel = d.get("selector").cloned().unwrap_or(Value::Null);
        let mut df = derived_base.clone();
        df["decision_id"] = json!(s(d, "id"));
        df["block_id"] = json!(s(&sel, "block_id"));
        rule_entries.push(json!({
            "id": aid,
            "description": s(&r, "text"),
            "severity": s(&r, "severity"),
            "derived_from": df
        }));
        rule_meta.push(json!({"id": aid, "applies_to": applies, "landing": landing, "severity": s(&r, "severity"), "decision_id": s(d, "id")}));
        if landing == "slot_constraint" {
            slot_accept.entry(applies.clone()).or_default().push(aid.clone());
            slot_rule_constraints.entry(applies.clone()).or_default().push(r.get("constraint").cloned().unwrap_or(Value::Null));
        } else if landing == "slot_acceptance" {
            slot_accept.entry(applies.clone()).or_default().push(aid.clone());
        }
    }

    // ---- slots
    let mut spec_slots: Vec<Value> = Vec::new();
    let mut slot_ids: Vec<Value> = Vec::new();
    for d in &decisions {
        if s(d, "role") != "slot" {
            continue;
        }
        let sp = d.get("slot").cloned().unwrap_or(Value::Null);
        let sid = s(&sp, "slot_id").to_string();
        let example = s(&sp, "example").to_string();
        let mut constraints: Vec<Value> = sp.get("constraints").and_then(Value::as_array).cloned().unwrap_or_default();
        if let Some(extra) = slot_rule_constraints.get(&sid) {
            constraints.extend(extra.iter().cloned());
        }
        let budget = match sp.get("budget").filter(|b| b.is_object()) {
            Some(b) => b.clone(),
            None => {
                let mc = std::cmp::max(256usize, example.chars().count() * 4);
                json!({"max_chars": mc})
            }
        };
        let accept: Vec<Value> = slot_accept.get(&sid).map(|v| v.iter().map(|x| json!(x)).collect()).unwrap_or_default();
        slot_ids.push(json!(sid));
        spec_slots.push(json!({
            "id": sid,
            "name": s(&sp, "name"),
            "section": "SEC-01",
            "kind": s(&sp, "kind"),
            "required": sp.get("required").cloned().unwrap_or(json!(true)),
            "constraints": constraints,
            "examples": [example],
            "acceptance": accept,
            "budget": budget
        }));
    }

    // ---- assets (dedupe by id = content digest id)
    let mut asset_docs: BTreeMap<String, Value> = BTreeMap::new();
    let mut asset_contents: BTreeMap<String, Vec<u8>> = BTreeMap::new();
    let mut asset_refs: Vec<Value> = Vec::new();
    let mut asset_files: Vec<Value> = Vec::new();
    for d in &decisions {
        if s(d, "role") != "asset" {
            continue;
        }
        let ap = d.get("asset").cloned().unwrap_or(Value::Null);
        let aid = s(&ap, "id").to_string();
        if asset_docs.contains_key(&aid) {
            continue;
        }
        let sel = d.get("selector").cloned().unwrap_or(Value::Null);
        let bid = s(&sel, "block_id");
        let block = match find_block_index(&blocks, bid) {
            Some(bi) => blocks[bi].clone(),
            None => return Err(CoreError::new("NF-RFL-010").with_message(format!("asset {aid} 的源块不存在"))),
        };
        let text = resolve_slice(&block, &sel).map(|x| x.2).map_err(|m| CoreError::new("NF-RFL-010").with_message(format!("asset 选区无法解析：{m}")))?;
        let digest = s(&ap, "digest").to_string();
        let size = text.len() as u64;
        let mut df = derived_base.clone();
        df["decision_id"] = json!(s(d, "id"));
        df["block_id"] = json!(bid);
        let created_at = {
            let u = s(order, "updated_at");
            if u.is_empty() { s(order, "created_at").to_string() } else { u.to_string() }
        };
        let source_label = s(&ap, "source_label").to_string();
        let mime = ap.get("mime").and_then(Value::as_str).unwrap_or("text/plain; charset=utf-8");
        let mut doc = Map::new();
        doc.insert("schema".into(), json!("nf-asset/1"));
        doc.insert("id".into(), json!(aid));
        doc.insert("kind".into(), json!(s(&ap, "kind")));
        doc.insert("name".into(), json!(s(&ap, "name")));
        doc.insert("digest".into(), json!(digest));
        doc.insert("size".into(), json!(size));
        doc.insert("mime".into(), json!(mime));
        doc.insert("license".into(), json!(s(&ap, "license")));
        doc.insert("source".into(), json!({"kind": "capture", "ref": format!("reflow:{reflow_id}#{}", s(d, "id")), "name": source_label}));
        doc.insert("created_at".into(), json!(created_at));
        doc.insert("derived_from".into(), df);
        if let Some(tags) = ap.get("tags") {
            doc.insert("tags".into(), tags.clone());
        }
        let doc_val = Value::Object(doc);
        if let Some(first) = validate("nf-asset", &doc_val).first() {
            return Err(CoreError::new("NF-RFL-010").with_message(format!("新 asset 未过 nf-asset/1：{} @ {}", first.message, first.path)));
        }
        asset_contents.insert(digest.clone(), text.clone().into_bytes());
        asset_docs.insert(aid.clone(), doc_val);
        asset_refs.push(json!({"kind": "asset", "ref": aid, "digest": digest}));
        asset_files.push(json!({"id": aid, "digest": digest}));
    }

    // ---- spec
    let spec = json!({
        "schema": "nf-md-spec/1",
        "id": s(target.get("spec").unwrap_or(&Value::Null), "id"),
        "title": format!("{title} · 回槽规范"),
        "domain": "reflow",
        "version": "0.1.0",
        "heading_level": 2,
        "sections": [{"id": "SEC-01", "title": "回槽正文", "order": 1, "required": true, "slots": slot_ids}],
        "slots": spec_slots,
        "constraints": [],
        "acceptance": rule_entries,
        "references": asset_refs
    });
    let srep = crate::ops::spec::validate_spec(&spec);
    if srep.has_error() {
        return Err(CoreError::new("NF-RFL-010").with_message(format!("新 spec 未过 spec-validate：{}", first_error_message(&srep.to_value()))));
    }

    // ---- graph (回放式做法的真实 pipeline 快照：无外部模块步骤)
    let mut graph_in: Vec<Value> = slot_ids.clone();
    if graph_in.is_empty() {
        graph_in.push(json!("inputs"));
    }
    let graph = json!({
        "schema": "nf-pipeline-graph/2",
        "id": s(target.get("graph").unwrap_or(&Value::Null), "id"),
        "version": "0.1.0",
        "title": format!("{title} · 回槽回放图"),
        "mode": "simple",
        "nodes": [{
            "id": "N01", "kind": "stage", "title": "回槽回放（template + slots）",
            "ports": {"in": graph_in, "out": ["markdown"]}
        }],
        "edges": [],
        "weights": {"N01": 100},
        "params": {},
        "settings": {"required_stages": ["N01"]}
    });
    if let Some(first) = validate("nf-pipeline-graph-v2", &graph).first() {
        return Err(CoreError::new("NF-RFL-010").with_message(format!("新 graph 未过 nf-pipeline-graph/2：{} @ {}", first.message, first.path)));
    }

    // ---- template files
    let mut files: BTreeMap<String, Vec<u8>> = BTreeMap::new();
    files.insert("template.md".into(), template_text.as_bytes().to_vec());
    files.insert("spec.json".into(), cbytes(&spec)?);
    files.insert("pipeline.json".into(), cbytes(&graph)?);
    let protocol = json!({
        "schema": "nf-reflow-protocol/1",
        "reflow_id": reflow_id,
        "reflow_digest": reflow_digest,
        "compare_rule": s(&replay, "compare_rule"),
        "template": "template.md",
        "slots": slot_ids,
        "inputs": replay.get("inputs").cloned().unwrap_or(json!({})),
        "rules": rule_meta,
        "assets": asset_files
    });
    files.insert("protocol.json".into(), cbytes(&protocol)?);
    let prov = json!({
        "schema": "nf-reflow-provenance/1",
        "reflow_id": reflow_id,
        "reflow_digest": reflow_digest,
        "derived_from": derived_base,
        "decisions": decisions.iter().map(|d| json!({"id": s(d, "id"), "role": s(d, "role"), "selector": d.get("selector").cloned().unwrap_or(Value::Null)})).collect::<Vec<_>>()
    });
    files.insert("provenance.json".into(), cbytes(&prov)?);
    files.insert("replay.json".into(), cbytes(&replay)?);
    let mut tmpl_assets: Vec<Value> = Vec::new();
    for (aid, content) in &asset_contents {
        let path = format!("assets/{aid}.txt");
        files.insert(path.clone(), content.clone());
        tmpl_assets.push(json!({"path": path, "sha256": sha256_hex(content), "size": content.len() as u64}));
    }
    let mut tree_input: Vec<Value> = Vec::new();
    for (p, b) in &files {
        tree_input.push(json!({"path": p, "sha256": sha256_hex(b), "size": b.len() as u64}));
    }
    let tree = sha256_hex(&canonical_bytes(&Value::Array(tree_input))?);
    let template_doc = json!({
        "schema": "nf-template/1",
        "manifest": {
            "id": s(target.get("template").unwrap_or(&Value::Null), "id"),
            "version": "0.1.0",
            "title": format!("{title} · 回槽模板"),
            "description": "V6-11 回槽生成的可复用模板：用原样例输入回放原 artifact digest matched。"
        },
        "template_md": {"path": "template.md", "sha256": sha256_hex(template_text.as_bytes())},
        "spec": {"path": "spec.json", "sha256": sha256_hex(&files["spec.json"])},
        "protocol": {"path": "protocol.json", "sha256": sha256_hex(&files["protocol.json"])},
        "pipeline": {"path": "pipeline.json", "sha256": sha256_hex(&files["pipeline.json"])},
        "assets": tmpl_assets,
        "hashes": {"tree": tree, "count": files.len()},
        "compat": {"min_app_version": "0.1.0", "schema_version": 1},
        "derived_from": derived_base
    });
    if let Some(first) = validate("nf-template", &template_doc).first() {
        return Err(CoreError::new("NF-RFL-010").with_message(format!("新 template 未过 nf-template/1：{} @ {}", first.message, first.path)));
    }

    // ---- recipe
    let rid = s(target.get("recipe").unwrap_or(&Value::Null), "id").to_string();
    let seed12 = rid.strip_prefix("rcp-rfl-").unwrap_or("000000000000").to_string();
    let pack = match source.get("pack_ref").filter(|p| p.is_object()) {
        Some(p) => p.clone(),
        None => json!({"id": format!("rfl-pack-{seed12}"), "version": "0.1.0", "tree": tree}),
    };
    let form_raw = order.pointer("/targets/0/form").and_then(Value::as_str).unwrap_or("other");
    let form = if ["longform", "report", "tutorial", "qa", "cards", "script", "paper", "other"].contains(&form_raw) { form_raw } else { "other" };
    let mut refs = Map::new();
    refs.insert("pack".into(), pack);
    refs.insert("graph".into(), json!({"id": s(target.get("graph").unwrap_or(&Value::Null), "id"), "version": "0.1.0", "digest": digest_value(&graph)?}));
    refs.insert("spec".into(), json!({"id": s(target.get("spec").unwrap_or(&Value::Null), "id"), "version": "0.1.0", "digest": digest_value(&spec)?}));
    if !asset_docs.is_empty() {
        let mut arrv: Vec<Value> = Vec::new();
        for (aid, doc) in &asset_docs {
            arrv.push(json!({"key": aid, "version": "1.0.0", "digest": s(doc, "digest")}));
        }
        refs.insert("assets".into(), Value::Array(arrv));
    }
    let recipe = json!({
        "schema": "nf-recipe/1",
        "id": rid,
        "version": "0.1.0",
        "title": format!("{title} · 回槽做法"),
        "form": form,
        "refs": Value::Object(refs),
        "output_presets": ["md-reflow"],
        "derived_from": derived_base
    });
    if let Some(first) = validate("nf-recipe", &recipe).first() {
        return Err(CoreError::new("NF-RFL-010").with_message(format!("新 recipe 未过 nf-recipe/1：{} @ {}", first.message, first.path)));
    }

    // ---- recipe-card 的样例证据（同一 replay）
    let inputs = replay.get("inputs").cloned().unwrap_or(json!({}));
    let input_digest = digest_value(&inputs)?;
    let examples = json!({
        "example": {"name": "reflow-sample", "input": inputs, "expected_output_digest": replay.get("expected_digest").cloned().unwrap_or(Value::Null)},
        "example_results": [{
            "name": "reflow-sample",
            "input_digest": input_digest,
            "ok": replay.get("matched").and_then(Value::as_bool).unwrap_or(false),
            "output_digest": replay.get("actual_digest").cloned().unwrap_or(Value::Null),
            "run_ref": replay.get("replay_ref").cloned().unwrap_or(Value::Null)
        }]
    });

    Ok(Artifacts { spec, graph, template_doc, recipe, template_files: files, asset_docs, asset_contents, examples, rule_entries, template_tree: tree })
}

struct CheckOutcome {
    report: Value,
    reflow: Value,
    artifacts: Option<Artifacts>,
}

fn check_internal(
    reflow_in: &Value,
    order: &Value,
    run: &Value,
    provenance: &Value,
    artifact_text: &str,
    document: &Value,
    iade_blocks: Option<&Vec<Value>>,
    template_override: Option<&str>,
) -> Result<CheckOutcome, CoreError> {
    if let Some(first) = validate(REFLOW_SCHEMA, reflow_in).first() {
        return Err(CoreError::new("NF-E-002").with_message(format!("reflow 不满足 nf-recipe-reflow/1：{} @ {}", first.message, first.path)));
    }
    let reflow = reflow_in.clone();
    let compare_rule = s(&reflow["source"], "compare_rule").to_string();
    let pack_ref = reflow.pointer("/source/pack_ref").cloned();
    let mut issues: Vec<Value> = Vec::new();
    let mut stale = false;
    match build_source(order, run, provenance, artifact_text, document, iade_blocks, &compare_rule, pack_ref) {
        Ok(cur) => {
            if digest_value(&cur)? != digest_value(&reflow["source"])? {
                stale = true;
                issues.push(issue("NF-RFL-008", "$.source", "当前 order/run/provenance/artifact/块文档 与草案 source 快照不一致（源已变 stale）", fix_of("NF-RFL-008")));
            }
        }
        Err(e) => {
            stale = true;
            issues.push(issue("NF-RFL-008", "$.source", format!("回槽源不可用/已变（{}）：{}", e.code, e.message), fix_of("NF-RFL-008")));
        }
    }
    let analysis = analyze(&reflow);
    issues.extend(analysis.issues.clone());
    let counts = analysis.counts;
    let coverage = analysis.coverage;
    let mut updated = reflow.clone();
    let mut actual: Option<String> = None;
    let mut matched = false;
    let mut artifacts: Option<Artifacts> = None;
    let mut derived = json!({
        "slot_count": counts[0],
        "fixed_count": counts[1],
        "asset_count": counts[2],
        "rule_count": counts[3],
        "omit_count": counts[4],
        "spec_digest": Value::Null,
        "template_digest": Value::Null,
        "recipe_digest": Value::Null,
        "template_sha256": Value::Null
    });
    let expected_cur = digest_for_rule(artifact_text, &compare_rule).ok();
    let replay_compare_ok = s(&reflow["replay"], "compare_rule") == compare_rule;
    if !replay_compare_ok {
        issues.push(issue("NF-RFL-005", "$.replay.compare_rule", "replay.compare_rule 必须等于 source.compare_rule", fix_of("NF-RFL-005")));
    }
    if !stale && analysis.issues.is_empty() {
        match build_derived_template(&reflow, artifact_text) {
            Ok(derived_tpl) => {
                let used_tpl = template_override.map(|x| x.to_string()).unwrap_or_else(|| derived_tpl.clone());
                let inputs = replay_inputs_from_decisions(&updated["decisions"]);
                let mut local: Vec<Value> = Vec::new();
                match &expected_cur {
                    Some(exp) => {
                        if exp != s(&reflow["replay"], "expected_digest") {
                            local.push(issue("NF-RFL-007", "$.replay.expected_digest", format!("expected_digest 必须是当前源 artifact 的摘要 {exp}"), fix_of("NF-RFL-007")));
                        }
                    }
                    None => local.push(issue("NF-RFL-007", "$.replay.expected_digest", "compare_rule 无法对当前源 artifact 求值", fix_of("NF-RFL-007"))),
                }
                if replay_compare_ok && local.is_empty() {
                    match render_replay(&used_tpl, &inputs).and_then(|rendered| digest_for_rule(&rendered, &compare_rule).map(|d| (rendered, d))) {
                        Ok((_text, act)) => {
                            actual = Some(act.clone());
                            matched = act == s(&reflow["replay"], "expected_digest");
                            if !matched {
                                local.push(issue("NF-RFL-007", "$.replay.matched", format!("样例回放不一致：expected={} actual={}（fixed 原文/槽位/omit/模板被改，或模板未复现原产物）", s(&reflow["replay"], "expected_digest"), act), fix_of("NF-RFL-007")));
                            }
                        }
                        Err(m) => local.push(issue("NF-RFL-007", "$.replay", format!("样例回放无法求值：{m}"), fix_of("NF-RFL-007"))),
                    }
                }
                issues.extend(local);
                {
                    let rr = &mut updated["replay"];
                    rr["compare_rule"] = json!(compare_rule);
                    rr["inputs"] = json!(inputs);
                    rr["actual_digest"] = actual.as_ref().map(|x| json!(x)).unwrap_or(Value::Null);
                    rr["matched"] = json!(matched);
                    rr["replay_ref"] = match &actual {
                        Some(a) => json!(replay_ref_of(s(&reflow["replay"], "expected_digest"), a)),
                        None => Value::Null,
                    };
                }
                let dg = compute_reflow_digest(&updated)?;
                updated["reflow_digest"] = json!(dg);
                match build_artifacts(&updated, order, &derived_tpl) {
                    Ok(a) => {
                        derived["spec_digest"] = json!(digest_value(&a.spec)?);
                        derived["template_digest"] = json!(digest_value(&a.template_doc)?);
                        derived["recipe_digest"] = json!(digest_value(&a.recipe)?);
                        derived["template_sha256"] = json!(sha256_hex(used_tpl.as_bytes()));
                        artifacts = Some(a);
                    }
                    Err(e) => {
                        issues.push(issue("NF-RFL-010", "$.derived", format!("生成新做法失败：{}", e.message), fix_of("NF-RFL-010")));
                    }
                }
            }
            Err(tpl_issues) => issues.extend(tpl_issues),
        }
    }
    if actual.is_none() {
        let inputs_fallback = replay_inputs_from_decisions(&updated["decisions"]);
        {
            let rr = &mut updated["replay"];
            rr["compare_rule"] = json!(compare_rule);
            rr["inputs"] = json!(inputs_fallback);
            rr["actual_digest"] = Value::Null;
            rr["matched"] = json!(false);
            rr["replay_ref"] = Value::Null;
        }
        let dg = compute_reflow_digest(&updated)?;
        updated["reflow_digest"] = json!(dg);
    }
    let state = if stale {
        "stale"
    } else if issues.is_empty() && matched && artifacts.is_some() {
        "verified"
    } else {
        "draft"
    };
    updated["state"] = json!(state);
    let ok = state == "verified";
    let verdict = if stale { "stale" } else if ok { "verified" } else { "blocked" };
    let report = json!({
        "schema": "nf-recipe-reflow-check/1",
        "reflow_id": s(&reflow, "id"),
        "reflow_digest": s(&updated, "reflow_digest"),
        "state": state,
        "ok": ok,
        "verdict": verdict,
        "issues": issues,
        "coverage": coverage,
        "replay": updated["replay"].clone(),
        "derived": derived
    });
    if let Some(first) = validate(CHECK_SCHEMA, &report).first() {
        return Err(CoreError::new("NF-RFL-012").with_message(format!("reflow-check 报告未过 nf-recipe-reflow-check/1：{} @ {}", first.message, first.path)));
    }
    if let Some(first) = validate(REFLOW_SCHEMA, &updated).first() {
        return Err(CoreError::new("NF-RFL-012").with_message(format!("reflow 未过 nf-recipe-reflow/1：{} @ {}", first.message, first.path)));
    }
    Ok(CheckOutcome { report, reflow: updated, artifacts })
}

fn req_text<'a>(req: &'a Value, key: &str) -> Result<&'a str, CoreError> {
    req.get(key)
        .and_then(Value::as_str)
        .filter(|s| !s.is_empty())
        .ok_or_else(|| CoreError::new("NF-RFL-002").with_message(format!("缺 {key}（需要真实 artifact 正文/块话内容源，不编正文）")))
}

pub fn reflow_check_op(req: &Value) -> OpOutcome {
    let reflow = req_value(req, "reflow")?;
    let order = req_value(req, "order")?;
    let run = req_value(req, "run")?;
    let provenance = req_value(req, "provenance")?;
    let document = req_value(req, "document")?;
    let artifact_text = req_text(req, "artifact_text")?;
    let iade_blocks = req.get("iade_blocks").and_then(Value::as_array).cloned();
    let template_override = req.get("template_text").and_then(Value::as_str);
    let outcome = check_internal(reflow, order, run, provenance, artifact_text, document, iade_blocks.as_ref(), template_override)?;
    Ok((0, json!({"report": outcome.report, "reflow": outcome.reflow})))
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
            fs::create_dir_all(parent).map_err(|e| CoreError::new("NF-RFL-010").with_message(format!("创建目录失败 {}：{e}", parent.display())))?;
        }
        let tmp = target.with_file_name(format!(".rfltmp-{pid}-{i}"));
        if let Err(e) = fs::write(&tmp, bytes) {
            for (t, _) in &temps {
                let _ = fs::remove_file(t);
            }
            let _ = fs::remove_file(&tmp);
            return Err(CoreError::new("NF-RFL-010").with_message(format!("写临时文件失败 {}：{e}", tmp.display())));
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
            return Err(CoreError::new("NF-RFL-010").with_message(format!("入库写盘失败，已回滚：{e}")));
        }
        done.push((target.clone(), prev));
    }
    Ok(())
}

pub fn reflow_apply_op(req: &Value) -> OpOutcome {
    let root_s = crate::ops::req_str(req, "root")?;
    if req.get("confirm").and_then(Value::as_bool) != Some(true) {
        return Err(CoreError::new("NF-RFL-009").with_message("apply 需要显式 confirm（--confirm / params._meta.consent=true）才能写库；未确认不写任何文件"));
    }
    let reflow = req_value(req, "reflow")?;
    let order = req_value(req, "order")?;
    let run = req_value(req, "run")?;
    let provenance = req_value(req, "provenance")?;
    let document = req_value(req, "document")?;
    let artifact_text = req_text(req, "artifact_text")?;
    let iade_blocks = req.get("iade_blocks").and_then(Value::as_array).cloned();
    let template_override = req.get("template_text").and_then(Value::as_str);
    let outcome = check_internal(reflow, order, run, provenance, artifact_text, document, iade_blocks.as_ref(), template_override)?;
    let report = &outcome.report;
    if report.get("ok").and_then(Value::as_bool) != Some(true) {
        let first = report["issues"].as_array().and_then(|a| a.first()).cloned().unwrap_or_else(|| json!({}));
        let c = s(&first, "code");
        let code = if c.starts_with("NF-RFL-") { c } else { "NF-RFL-007" };
        return Err(CoreError::new(code)
            .with_message(format!("回槽校验未通过（verdict={}）：{}", s(report, "verdict"), s(&first, "message")))
            .at(s(&first, "path"))
            .with_fix(s(&first, "fix")));
    }
    let rd = s(&outcome.reflow, "reflow_digest").to_string();
    if let Some(exp) = req.get("expect_digest").and_then(Value::as_str) {
        if !exp.is_empty() && exp != rd {
            return Err(CoreError::new("NF-RFL-009").with_message(format!("expect_digest={exp} 与当前 reflow_digest={rd} 不符（草案已改，先重新 check）")));
        }
    }
    let artifacts = outcome
        .artifacts
        .ok_or_else(|| CoreError::new("NF-RFL-010").with_message("check 通过但没有生成产物（内部不一致）"))?;
    let root = PathBuf::from(root_s.replace('\\', "/"));
    let md = fs::metadata(&root).map_err(|e| CoreError::new("NF-RFL-010").with_message(format!("root 不存在/不可读：{root_s}（{e}）")))?;
    if !md.is_dir() {
        return Err(CoreError::new("NF-RFL-010").with_message(format!("root 不是目录：{root_s}")));
    }
    let rid = s(&artifacts.recipe, "id").to_string();
    let sid = s(&artifacts.spec, "id").to_string();
    let gid = s(&artifacts.graph, "id").to_string();
    let tid = artifacts.template_doc.pointer("/manifest/id").and_then(Value::as_str).unwrap_or("").to_string();
    let mut applied = outcome.reflow.clone();
    applied["state"] = json!("applied");
    if let Some(first) = validate(REFLOW_SCHEMA, &applied).first() {
        return Err(CoreError::new("NF-RFL-012").with_message(format!("applied reflow 未过 schema：{} @ {}", first.message, first.path)));
    }
    let applied_bytes = cbytes(&applied)?;
    let applied_rel = format!("reflows/applied/{}-{}.json", s(&applied, "id"), &rd[..12]);
    let draft_rel = format!("reflows/{}.json", s(&applied, "id"));
    let mut files: BTreeMap<String, Vec<u8>> = BTreeMap::new();
    files.insert(format!("recipes/{rid}.json"), cbytes(&artifacts.recipe)?);
    files.insert(format!("specs/{sid}.json"), cbytes(&artifacts.spec)?);
    files.insert(format!("graphs/{gid}.json"), cbytes(&artifacts.graph)?);
    files.insert(format!("templates/{tid}.json"), cbytes(&artifacts.template_doc)?);
    for (rel, bytes) in &artifacts.template_files {
        files.insert(format!("templates/{tid}/{rel}"), bytes.clone());
    }
    for (aid, doc) in &artifacts.asset_docs {
        files.insert(format!("assets/{aid}.json"), cbytes(doc)?);
    }
    for (digest, bytes) in &artifacts.asset_contents {
        files.insert(format!("assets/content/{digest}"), bytes.clone());
    }
    files.insert(format!("recipe-examples/{rid}.json"), cbytes(&artifacts.examples)?);
    files.insert(applied_rel.clone(), applied_bytes.clone());
    files.insert(draft_rel.clone(), applied_bytes.clone());

    let mut pending: Vec<(String, Vec<u8>)> = Vec::new();
    let mut already_applied = false;
    for (rel, bytes) in &files {
        let p = path_of(&root, rel);
        if p.exists() {
            if p.is_dir() {
                return Err(CoreError::new("NF-RFL-009").with_message(format!("目标路径是目录，拒绝覆盖：{rel}")));
            }
            if rel == &draft_rel {
                if fs::read(&p).ok().as_deref() == Some(bytes.as_slice()) {
                    continue;
                }
                pending.push((rel.clone(), bytes.clone()));
                continue;
            }
            let cur = fs::read(&p).map_err(|e| CoreError::new("NF-RFL-010").with_message(format!("读取已有文件失败 {rel}：{e}")))?;
            if &cur != bytes {
                // 资产按内容去重：同 digest 的资产已存在（另一份决定的 provenance/name 不同）时复用旧资产，不覆盖旧对象。
                let mut reused = false;
                if rel.starts_with("assets/") && rel.ends_with(".json") {
                    if let (Ok(cur_doc), Ok(plan_doc)) = (serde_json::from_slice::<Value>(&cur), serde_json::from_slice::<Value>(bytes)) {
                        let dg = s(&plan_doc, "digest");
                        if !dg.is_empty() && s(&cur_doc, "digest") == dg
                            && path_of(&root, &format!("assets/content/{dg}")).is_file()
                        {
                            reused = true;
                        }
                    }
                }
                if !reused {
                    return Err(CoreError::new("NF-RFL-009").with_message(format!("目标库已存在不同内容，拒绝覆盖：{rel}（换新草案/新版本，不改旧对象）")));
                }
            } else if rel == &applied_rel {
                already_applied = true;
            }
        } else {
            pending.push((rel.clone(), bytes.clone()));
        }
    }
    atomic_write_many(&root, &pending)?;
    let mut assets_out: Vec<Value> = Vec::new();
    for (aid, doc) in &artifacts.asset_docs {
        assets_out.push(json!({
            "id": aid, "kind": s(doc, "kind"), "name": s(doc, "name"), "digest": s(doc, "digest"),
            "size": doc.get("size").cloned().unwrap_or(json!(0)),
            "path": format!("assets/{aid}.json"),
            "content_path": format!("assets/content/{}", s(doc, "digest"))
        }));
    }
    let template_tree = s(artifacts.template_doc.pointer("/hashes").unwrap_or(&Value::Null), "tree");
    let result = json!({
        "applied": true,
        "already_applied": already_applied,
        "reflow_id": s(&applied, "id"),
        "reflow_digest": rd,
        "replay": applied["replay"].clone(),
        "recipe": {"id": rid, "version": "0.1.0", "digest": digest_value(&artifacts.recipe)?, "path": format!("recipes/{rid}.json")},
        "spec": {"id": sid, "version": "0.1.0", "digest": digest_value(&artifacts.spec)?, "path": format!("specs/{sid}.json")},
        "graph": {"id": gid, "version": "0.1.0", "digest": digest_value(&artifacts.graph)?, "path": format!("graphs/{gid}.json")},
        "template": {
            "id": tid, "version": "0.1.0", "digest": digest_value(&artifacts.template_doc)?,
            "path": format!("templates/{tid}.json"), "dir": format!("templates/{tid}"),
            "tree": template_tree, "count": artifacts.template_files.len(),
            "template_md": format!("templates/{tid}/template.md")
        },
        "assets": assets_out,
        "rules": artifacts.rule_entries,
        "paths": files.keys().cloned().collect::<Vec<_>>(),
        "reflow_path": draft_rel,
        "applied_path": applied_rel,
        "root": root_s,
        "reflow": applied
    });
    Ok((0, result))
}

pub fn reflow_show(req: &Value) -> OpOutcome {
    let root_s = crate::ops::req_str(req, "root")?;
    let rid = crate::ops::req_str(req, "reflow_id")?;
    let ok_id = rid.len() == 20 && rid.starts_with("rfl_") && rid[4..].bytes().all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase());
    if !ok_id {
        return Err(CoreError::new("NF-RFL-011").with_message(format!("非法 reflow_id：{rid}（rfl_<16 位小写 hex>）")));
    }
    let root = PathBuf::from(root_s.replace('\\', "/"));
    let p = root.join("reflows").join(format!("{rid}.json"));
    if !p.is_file() {
        return Err(CoreError::new("NF-RFL-011").with_message(format!("回槽草案不存在：{rid}（{}）", p.display())));
    }
    let bytes = fs::read(&p).map_err(|e| CoreError::new("NF-RFL-011").with_message(format!("读取草案失败：{e}")))?;
    let v: Value = serde_json::from_slice(&bytes).map_err(|e| CoreError::new("NF-RFL-011").with_message(format!("草案不是合法 JSON：{e}")))?;
    if let Some(first) = validate(REFLOW_SCHEMA, &v).first() {
        return Err(CoreError::new("NF-RFL-012").with_message(format!("草案未过 nf-recipe-reflow/1：{} @ {}", first.message, first.path)));
    }
    Ok((0, v))
}

pub fn reflow_start(req: &Value) -> OpOutcome {
    let order = req_value(req, "order")?;
    let run = req_value(req, "run")?;
    let provenance = req.get("provenance").filter(|v| v.is_object()).ok_or_else(|| {
        CoreError::new("NF-RFL-002").with_message("没有 provenance：只有 step artifact 摘要不能回槽（先带 --spec/--inputs 产出 result.md+provenance.json；无出处样张属 V6-12，未做）")
    })?;
    let artifact_text = req.get("artifact_text").and_then(Value::as_str).filter(|s| !s.is_empty()).ok_or_else(|| {
        CoreError::new("NF-RFL-002").with_message("没有 artifact 正文（只有 step artifact 摘要）；不编正文")
    })?;
    let document = req.get("document").filter(|v| v.is_object()).ok_or_else(|| {
        CoreError::new("NF-RFL-002").with_message("没有块化内容源 document（nf-sdir/1 或 nf-iade-document/1）；不编块")
    })?;
    let iade_blocks = req.get("iade_blocks").and_then(Value::as_array).cloned();
    let compare_rule = req.get("compare_rule").and_then(Value::as_str).unwrap_or("exact_bytes");
    if compare_rule != "exact_bytes" && compare_rule != "canonical_json" {
        return Err(CoreError::new("NF-RFL-007").with_message(format!("未知 compare_rule={compare_rule}（只收 exact_bytes / canonical_json）")));
    }
    let pack_ref = req.get("pack_ref").filter(|v| v.is_object()).cloned();
    let source = build_source(order, run, provenance, artifact_text, document, iade_blocks.as_ref(), compare_rule, pack_ref)?;
    let expected_digest = match compare_rule {
        "exact_bytes" => sha256_hex(artifact_text.as_bytes()),
        _ => digest_for_rule(artifact_text, "canonical_json").map_err(|m| CoreError::new("NF-RFL-007").with_message(format!("canonical_json 要求 artifact 是合法 JSON：{m}")))?,
    };
    let rid = format!("rfl_{}", &digest_value(&source)?[..16]);
    let empty_dec = Value::Array(vec![]);
    let target = compute_target(&source, &empty_dec)?;
    let raw_digest = sha256_hex(artifact_text.as_bytes());
    let mut r = json!({
        "schema": "nf-recipe-reflow/1",
        "id": rid,
        "state": "draft",
        "source": source,
        "decisions": [],
        "target": target,
        "replay": {
            "compare_rule": compare_rule,
            "expected_digest": expected_digest,
            "actual_digest": Value::Null,
            "matched": false,
            "inputs": {},
            "replay_ref": Value::Null
        },
        "derived_from": {
            "artifact_digest": raw_digest,
            "order_ref": source["order_ref"].clone(),
            "run_ref": source["run_ref"].clone(),
            "provenance_digest": s(provenance, "provenance_digest")
        },
        "reflow_digest": ""
    });
    let d = compute_reflow_digest(&r)?;
    r["reflow_digest"] = json!(d);
    if let Some(first) = validate(REFLOW_SCHEMA, &r).first() {
        return Err(CoreError::new("NF-RFL-012").with_message(format!("reflow-start 输出未过 nf-recipe-reflow/1：{} @ {}", first.message, first.path)));
    }
    Ok((0, r))
}
