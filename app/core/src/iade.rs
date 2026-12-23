//! IADE 共享数据面（v0）：工作区索引 + 文本对象 + 语义块 + 标注 + 搜索。
//!
//! 存储布局（home 由调用方给，通常是用户数据目录）：
//! - `iade/workspace.json`：nf-iade-workspace/1 索引（来源/文档/标注，不存正文）
//! - `iade/objects/<sha256>.txt`：正文对象
//! - `iade/blocks/<document_id>.json`：语义块（派生缓存，可重建）
//!
//! 不复制正文到索引；所有写盘先写临时文件再 rename。

use crate::canonical::sha256_hex;
use crate::error::CoreError;
use crate::error::OpOutcome;
use crate::ops::{opt_bool, opt_str, req_str, usage};
use crate::schema::validate;
use serde_json::{json, Map, Value};
use flate2::read::ZlibDecoder;
use std::collections::HashMap;
use std::fs;
use std::io::Read;
use std::path::{Path, PathBuf};

const WS_SCHEMA: &str = "nf-iade-workspace/1";
const DEFAULT_AT: &str = "1970-01-01T00:00:00Z";

fn home_of(req: &Value) -> Result<PathBuf, CoreError> {
    let home = req_str(req, "home")?;
    if home.trim().is_empty() {
        return Err(usage("home 不能为空"));
    }
    let path = PathBuf::from(home.replace('\\', "/"));
    fs::create_dir_all(path.join("iade")).map_err(io_err)?;
    Ok(path)
}

fn io_err(e: std::io::Error) -> CoreError {
    CoreError::new("NF-IADE-005").with_message(format!("IADE IO: {e}"))
}

fn ws_path(home: &Path) -> PathBuf {
    home.join("iade").join("workspace.json")
}

fn claims_path(home: &Path) -> PathBuf {
    home.join("iade").join("claims.json")
}

fn object_path(home: &Path, digest: &str) -> PathBuf {
    home.join("iade").join("objects").join(format!("{digest}.txt"))
}

fn blocks_path(home: &Path, doc: &str) -> PathBuf {
    home.join("iade").join("blocks").join(format!("{doc}.json"))
}

fn atomic_write(path: &Path, bytes: &[u8]) -> Result<(), CoreError> {
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent).map_err(io_err)?;
    }
    let tmp = path.with_extension("tmp");
    fs::write(&tmp, bytes).map_err(io_err)?;
    fs::rename(&tmp, path).map_err(io_err)
}

fn now(req: &Value) -> String {
    req.get("created_at")
        .and_then(|v| v.as_str())
        .unwrap_or(DEFAULT_AT)
        .to_string()
}

fn new_workspace(created_at: &str) -> Value {
    json!({
        "schema": WS_SCHEMA,
        "version": 1,
        "created_at": created_at,
        "updated_at": created_at,
        "sources": [],
        "documents": [],
        "annotations": []
    })
}

fn load_workspace(home: &Path, created_at: &str) -> Result<Value, CoreError> {
    let path = ws_path(home);
    if !path.is_file() {
        let ws = new_workspace(created_at);
        save_workspace(home, &ws)?;
        return Ok(ws);
    }
    let text = fs::read_to_string(&path).map_err(io_err)?;
    let ws: Value = serde_json::from_str(&text)
        .map_err(|e| CoreError::new("NF-IADE-002").with_message(format!("workspace.json 非法: {e}")))?;
    if ws.get("schema").and_then(|v| v.as_str()) != Some(WS_SCHEMA) {
        return Err(CoreError::new("NF-IADE-002")
            .with_message("workspace schema 不是 nf-iade-workspace/1"));
    }
    Ok(ws)
}

fn save_workspace(home: &Path, ws: &Value) -> Result<(), CoreError> {
    let issues = validate("nf-iade-workspace", ws);
    if let Some(first) = issues.first() {
        return Err(CoreError::new("NF-IADE-002")
            .with_message(format!("workspace 不满足 schema: {} @ {}", first.message, first.path)));
    }
    let bytes = serde_json::to_vec_pretty(ws)
        .map_err(|e| CoreError::new("NF-IADE-002").with_message(format!("workspace 序列化失败: {e}")))?;
    atomic_write(&ws_path(home), &bytes)
}

fn load_claims(home: &Path) -> Value {
    fs::read(claims_path(home)).ok()
        .and_then(|bytes| serde_json::from_slice::<Value>(&bytes).ok())
        .filter(|v| v.is_array())
        .unwrap_or_else(|| json!([]))
}

fn save_claims(home: &Path, claims: &Value) -> Result<(), CoreError> {
    let path = claims_path(home);
    if let Some(parent) = path.parent() { fs::create_dir_all(parent).map_err(io_err)?; }
    let bytes = serde_json::to_vec_pretty(claims).map_err(|e| CoreError::new("NF-IADE-001").with_message(e.to_string()))?;
    atomic_write(&path, &bytes)
}

fn array_mut<'a>(ws: &'a mut Value, key: &str) -> &'a mut Vec<Value> {
    if !ws.get(key).map(|v| v.is_array()).unwrap_or(false) {
        ws[key] = Value::Array(Vec::new());
    }
    ws[key].as_array_mut().expect("array")
}

fn find_doc<'a>(ws: &'a Value, id: &str) -> Option<&'a Value> {
    ws["documents"].as_array()?.iter().find(|d| d["id"].as_str() == Some(id))
}

fn find_source<'a>(ws: &'a Value, id: &str) -> Option<&'a Value> {
    ws["sources"].as_array()?.iter().find(|d| d["id"].as_str() == Some(id))
}

fn text_of(home: &Path, doc: &Value) -> Result<String, CoreError> {
    let digest = doc["text_digest"].as_str().unwrap_or("");
    fs::read_to_string(object_path(home, digest)).map_err(io_err)
}

fn blocks_from_text(document_id: &str, text: &str) -> Vec<Value> {
    let normalized = text.replace("\r\n", "\n");
    let mut rows = Vec::new();
    let mut ordinal = 0usize;
    for part in normalized.split("\n\n") {
        let trimmed = part.trim();
        if trimmed.is_empty() {
            continue;
        }
        let (kind, level) = if trimmed.starts_with('#') {
            let hashes = trimmed.chars().take_while(|c| *c == '#').count();
            ("heading", hashes.clamp(1, 6))
        } else if trimmed.starts_with("```") {
            ("code", 0)
        } else if trimmed.starts_with('>') {
            ("quote", 0)
        } else if trimmed.starts_with("- ") || trimmed.starts_with("* ") {
            ("list", 0)
        } else {
            ("paragraph", 0)
        };
        let block_id = format!("b_{}-{}", document_id.chars().take(8).collect::<String>(), ordinal);
        rows.push(json!({
            "schema": "nf-iade-block/1",
            "id": block_id,
            "document_id": document_id,
            "ordinal": ordinal,
            "kind": kind,
            "text": trimmed,
            "anchor": format!("/{ordinal}"),
            "content_digest": sha256_hex(trimmed.as_bytes()),
            "level": level
        }));
        ordinal += 1;
    }
    rows
}

fn load_blocks(home: &Path, doc: &Value) -> Result<Vec<Value>, CoreError> {
    let id = doc["id"].as_str().unwrap_or("");
    let path = blocks_path(home, id);
    if path.is_file() {
        let text = fs::read_to_string(&path).map_err(io_err)?;
        let parsed: Value = serde_json::from_str(&text)
            .map_err(|e| CoreError::new("NF-IADE-002").with_message(format!("blocks 非法: {e}")))?;
        if let Some(arr) = parsed.get("blocks").and_then(|v| v.as_array()) {
            return Ok(arr.clone());
        }
        if let Some(arr) = parsed.as_array() {
            return Ok(arr.clone());
        }
    }
    let text = text_of(home, doc)?;
    let blocks = blocks_from_text(id, &text);
    save_blocks(home, id, &blocks)?;
    Ok(blocks)
}

fn save_blocks(home: &Path, doc: &str, blocks: &[Value]) -> Result<(), CoreError> {
    for b in blocks {
        if let Some(first) = validate("nf-iade-block", b).first() {
            return Err(CoreError::new("NF-IADE-006")
                .with_message(format!("block {} 非法: {}", b["id"], first.message)));
        }
    }
    let payload = json!({"document_id": doc, "blocks": blocks});
    let bytes = serde_json::to_vec_pretty(&payload)
        .map_err(|e| CoreError::new("NF-IADE-002").with_message(e.to_string()))?;
    atomic_write(&blocks_path(home, doc), &bytes)
}

fn text_digest_of_blocks(blocks: &[Value]) -> (String, String) {
    let text = blocks
        .iter()
        .map(|b| b["text"].as_str().unwrap_or(""))
        .collect::<Vec<_>>()
        .join("\n\n");
    (sha256_hex(text.as_bytes()), text)
}

fn doc_id_for(text: &str) -> String {
    let digest = sha256_hex(text.as_bytes());
    format!("iade-{}", &digest[..12])
}

fn source_for(id: &str, name: &str, text_digest: &str, at: &str) -> Value {
    json!({
        "id": id,
        "name": name,
        "digest": text_digest,
        "text_digest": text_digest,
        "license_status": "needs-review",
        "tier": "C",
        "imported_at": at
    })
}

fn document_for(id: &str, name: &str, text_digest: &str, at: &str) -> Value {
    json!({
        "id": id,
        "source_id": id,
        "name": name,
        "text_digest": text_digest,
        "created_at": at
    })
}

fn put_document(ws: &mut Value, source: Value, document: Value) {
    let id = document["id"].as_str().unwrap_or("").to_string();
    let sources = array_mut(ws, "sources");
    sources.retain(|s| s["id"].as_str() != Some(&id));
    sources.push(source);
    let documents = array_mut(ws, "documents");
    documents.retain(|d| d["id"].as_str() != Some(&id));
    documents.push(document);
}

fn validate_annotation(a: &Value) -> Result<(), CoreError> {
    if let Some(first) = validate("nf-iade-annotation", a).first() {
        return Err(CoreError::new("NF-IADE-006")
            .with_message(format!("annotation 非法: {}", first.message)));
    }
    Ok(())
}

fn xml_unescape(s: &str) -> String {
    s.replace("&lt;", "<")
        .replace("&gt;", ">")
        .replace("&quot;", "\"")
        .replace("&apos;", "'")
        .replace("&amp;", "&")
}

fn strip_html(raw: &str) -> String {
    let script = regex::Regex::new(r"(?is)<(script|style)[^>]*>.*?</>").expect("regex");
    let text = script.replace_all(raw, "");
    let block = regex::Regex::new(r"(?is)</?(p|div|h[1-6]|li|tr|section|article|br|blockquote)[^>]*>").expect("regex");
    let text = block.replace_all(&text, "
");
    let tags = regex::Regex::new(r"(?is)<[^>]+>").expect("regex");
    let text = tags.replace_all(&text, "");
    xml_unescape(&text)
        .lines()
        .map(|l| l.trim())
        .filter(|l| !l.is_empty())
        .collect::<Vec<_>>()
        .join("

")
}

fn docx_text(path: &Path) -> Result<String, CoreError> {
    let entries = crate::zipsec::read_zip(path)?;
    let doc = entries
        .iter()
        .find(|e| e.name == "word/document.xml")
        .ok_or_else(|| CoreError::new("NF-IADE-004").with_message("DOCX 缺 word/document.xml"))?;
    let xml = String::from_utf8_lossy(&doc.data);
    let paras = regex::Regex::new(r"(?is)<w:p[^>]*>(.*?)</w:p>").expect("regex");
    let run = regex::Regex::new(r"(?is)<w:t[^>]*>(.*?)</w:t>").expect("regex");
    let mut blocks = Vec::new();
    for p in paras.captures_iter(&xml) {
        let mut line = String::new();
        for t in run.captures_iter(&p[1]) {
            line.push_str(&xml_unescape(&t[1]));
        }
        let trimmed = line.trim();
        if !trimmed.is_empty() {
            blocks.push(trimmed.to_string());
        }
    }
    if blocks.is_empty() {
        return Err(CoreError::new("NF-IADE-004").with_message("DOCX 无正文"));
    }
    Ok(blocks.join("

"))
}

fn epub_text(path: &Path) -> Result<String, CoreError> {
    let entries = crate::zipsec::read_zip(path)?;
    let mut parts = Vec::new();
    for entry in entries {
        let name = entry.name.to_lowercase();
        if name.ends_with(".xhtml") || name.ends_with(".html") || name.ends_with(".htm") {
            if let Ok(text) = String::from_utf8(entry.data) {
                let stripped = strip_html(&text);
                if !stripped.is_empty() {
                    parts.push(stripped);
                }
            }
        }
    }
    if parts.is_empty() {
        return Err(CoreError::new("NF-IADE-004").with_message("EPUB 无 HTML/XHTML 正文"));
    }
    Ok(parts.join("

"))
}

fn pdf_latin1(bytes: &[u8]) -> String {
    bytes.iter().map(|b| *b as char).collect()
}

fn pdf_unescape_bytes(raw: &str) -> Vec<u8> {
    let mut out = Vec::new();
    let mut chars = raw.chars();
    while let Some(c) = chars.next() {
        if c as u32 != 92 {
            if c as u32 <= 255 {
                out.push(c as u8);
            } else {
                let mut buf = [0u8; 4];
                out.extend_from_slice(c.encode_utf8(&mut buf).as_bytes());
            }
            continue;
        }
        match chars.next() {
            Some('n') => out.push(b'\n'),
            Some('r') => out.push(b'\r'),
            Some('t') => out.push(b'\t'),
            Some('b') => out.push(8),
            Some('f') => out.push(12),
            Some('(') => out.push(b'('),
            Some(')') => out.push(b')'),
            Some(x) if x as u32 == 92 => out.push(b'\\'),
            Some(x) if ('0'..='7').contains(&x) => {
                let mut value = x.to_digit(8).unwrap_or(0) as u8;
                for _ in 0..2 {
                    match chars.clone().next() {
                        Some(next) if ('0'..='7').contains(&next) => {
                            chars.next();
                            value = value.wrapping_mul(8).wrapping_add(next.to_digit(8).unwrap_or(0) as u8);
                        }
                        _ => break,
                    }
                }
                out.push(value);
            }
            Some('\n') => {}
            Some('\r') => {
                if chars.clone().next() == Some('\n') { chars.next(); }
            }
            Some(other) => {
                if other as u32 <= 255 { out.push(other as u8); }
            }
            None => {}
        }
    }
    out
}

fn pdf_hex_bytes(raw: &str) -> Option<Vec<u8>> {
    let clean: String = raw.chars().filter(|c| !c.is_whitespace()).collect();
    let mut bytes = Vec::with_capacity(clean.len() / 2 + 1);
    let cs: Vec<char> = clean.chars().collect();
    let mut i = 0;
    while i < cs.len() {
        let hi = cs[i].to_digit(16)?;
        let lo = if i + 1 < cs.len() { cs[i + 1].to_digit(16)? } else { 0 };
        bytes.push((hi * 16 + lo) as u8);
        i += 2;
    }
    Some(bytes)
}

fn pdf_hex_code(raw: &str) -> Option<Vec<u8>> {
    pdf_hex_bytes(raw)
}

fn pdf_cmap_unicode(raw: &str) -> Option<String> {
    let mut bytes = pdf_hex_bytes(raw)?;
    if bytes.starts_with(&[0xFE, 0xFF]) { bytes.drain(0..2); }
    if bytes.len() < 2 { return None; }
    let units: Vec<u16> = bytes.chunks_exact(2)
        .map(|p| ((p[0] as u16) << 8) | p[1] as u16).collect();
    String::from_utf16(&units).ok()
}

fn pdf_code_u32(bytes: &[u8]) -> Option<u32> {
    if bytes.is_empty() || bytes.len() > 4 { return None; }
    Some(bytes.iter().fold(0u32, |acc, b| (acc << 8) | *b as u32))
}

fn pdf_parse_cmap(text: &str, map: &mut HashMap<Vec<u8>, String>) {
    if let Ok(block_re) = regex::Regex::new(r"(?s)beginbfchar(.*?)endbfchar") {
        if let Ok(pair_re) = regex::Regex::new(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>") {
            for block in block_re.captures_iter(text) {
                for pair in pair_re.captures_iter(&block[1]) {
                    let Some(src) = pdf_hex_code(&pair[1]) else { continue; };
                    let Some(dst) = pdf_cmap_unicode(&pair[2]) else { continue; };
                    if !src.is_empty() && !dst.is_empty() { map.insert(src, dst); }
                }
            }
        }
    }
    if let Ok(block_re) = regex::Regex::new(r"(?s)beginbfrange(.*?)endbfrange") {
        if let Ok(range_re) = regex::Regex::new(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>") {
            for block in block_re.captures_iter(text) {
                for range in range_re.captures_iter(&block[1]) {
                    let (Some(lo), Some(hi), Some(dst)) = (
                        pdf_hex_code(&range[1]), pdf_hex_code(&range[2]), pdf_cmap_unicode(&range[3])
                    ) else { continue; };
                    let Some(lo_n) = pdf_code_u32(&lo) else { continue; };
                    let Some(hi_n) = pdf_code_u32(&hi) else { continue; };
                    if lo_n > hi_n || hi_n - lo_n > 65535 { continue; }
                    let Some(base) = dst.chars().next().map(|c| c as u32) else { continue; };
                    let width = lo.len();
                    for offset in 0..=(hi_n - lo_n) {
                        let mut code = Vec::with_capacity(width);
                        let value = lo_n + offset;
                        for shift in (0..width).rev() {
                            code.push(((value >> (shift * 8)) & 0xFF) as u8);
                        }
                        if let Some(ch) = char::from_u32(base + offset) {
                            map.insert(code, ch.to_string());
                        }
                    }
                }
            }
        }
    }
}

fn pdf_decode_bytes(bytes: &[u8], cmap: &HashMap<Vec<u8>, String>) -> String {
    if !cmap.is_empty() {
        let mut out = String::new();
        let mut i = 0;
        while i < bytes.len() {
            if i + 1 < bytes.len() {
                if let Some(text) = cmap.get(&bytes[i..i + 2]) {
                    out.push_str(text);
                    i += 2;
                    continue;
                }
            }
            if let Some(text) = cmap.get(&bytes[i..i + 1]) {
                out.push_str(text);
                i += 1;
                continue;
            }
            let ch = bytes[i] as char;
            if !ch.is_control() || ch == ' ' { out.push(ch); }
            i += 1;
        }
        return out;
    }
    if bytes.starts_with(&[0xFE, 0xFF]) && bytes.len() >= 2 {
        let units: Vec<u16> = bytes[2..].chunks_exact(2)
            .map(|p| ((p[0] as u16) << 8) | p[1] as u16).collect();
        if let Ok(text) = String::from_utf16(&units) { return text; }
    }
    String::from_utf8(bytes.to_vec()).unwrap_or_else(|_| pdf_latin1(bytes))
}

fn pdf_text(path: &Path) -> Result<String, CoreError> {
    let bytes = fs::read(path).map_err(io_err)?;
    if !bytes.starts_with(b"%PDF") {
        return Err(CoreError::new("NF-IADE-004").with_message("不是 PDF"));
    }
    let needle = b"stream";
    let end_needle = b"endstream";
    let mut pos = 0usize;
    let mut streams: Vec<Vec<u8>> = Vec::new();
    while let Some(found) = bytes[pos..].windows(needle.len()).position(|w| w == needle) {
        let stream_at = pos + found;
        let mut start = stream_at + needle.len();
        if bytes.get(start) == Some(&b'\r') { start += 1; }
        if bytes.get(start) == Some(&b'\n') { start += 1; }
        let end = match bytes[start..].windows(end_needle.len()).position(|w| w == end_needle) {
            Some(v) => start + v,
            None => break,
        };
        let dict_start = stream_at.saturating_sub(512);
        let dict = &bytes[dict_start..stream_at];
        let raw = &bytes[start..end];
        let mut data = raw.to_vec();
        if dict.windows(13).any(|w| w == b"ASCII85Decode") {
            let Some(decoded) = pdf_ascii85(&data) else {
                pos = end + end_needle.len();
                continue;
            };
            data = decoded;
        }
        if dict.windows(13).any(|w| w == b"ASCIIHexDecode") {
            let Some(decoded) = pdf_hex_text(&String::from_utf8_lossy(&data)) else {
                pos = end + end_needle.len();
                continue;
            };
            data = decoded.into_bytes();
        }
        let decoded = if dict.windows(11).any(|w| w == b"FlateDecode") {
            let mut decoder = ZlibDecoder::new(data.as_slice());
            let mut out = Vec::new();
            if decoder.read_to_end(&mut out).is_err() {
                pos = end + end_needle.len();
                continue;
            }
            out
        } else {
            data
        };
        streams.push(decoded);
        pos = end + end_needle.len();
    }

    let mut cmap: HashMap<Vec<u8>, String> = HashMap::new();
    for decoded in &streams {
        let text = pdf_latin1(decoded);
        if text.contains("begincmap") {
            pdf_parse_cmap(&text, &mut cmap);
        }
    }

    let mut texts = Vec::new();
    for decoded in &streams {
        let stream_text = pdf_latin1(decoded);
        if stream_text.contains("begincmap") { continue; }
        if !stream_text.contains("BT") && !stream_text.contains("Tj") && !stream_text.contains("TJ") { continue; }
        let tokens = regex::Regex::new(r"(?s)\((?:\\.|[^\\)])*\)|<([0-9A-Fa-f\s]+)>").expect("regex");
        for cap in tokens.captures_iter(&stream_text) {
            let bytes = if let Some(hex) = cap.get(1) {
                let Some(decoded) = pdf_hex_code(hex.as_str()) else { continue; };
                decoded
            } else {
                let inner = &cap[0][1..cap[0].len() - 1];
                pdf_unescape_bytes(inner)
            };
            let text = if cap.get(1).is_some() {
                if cmap.is_empty() { pdf_hex_text(&cap[1]).unwrap_or_default() }
                else { pdf_decode_bytes(&bytes, &cmap) }
            } else {
                pdf_decode_bytes(&bytes, &cmap)
            };
            if !text.trim().is_empty() { texts.push(text); }
        }
    }

    let mut text = String::new();
    for item in &texts {
        text.push_str(item);
        let trimmed = item.trim_end();
        let ends_sentence = trimmed.ends_with('.') || trimmed.ends_with('。')
            || trimmed.ends_with('!') || trimmed.ends_with('？') || trimmed.ends_with('?');
        if ends_sentence && trimmed.chars().count() >= 24 {
            text.push_str("\n\n");
        } else {
            text.push(' ');
        }
    }
    if text.trim().is_empty() {
        return Err(CoreError::new("NF-IADE-004").with_message("PDF 未提取到文本（可能是扫描件或字体编码）"));
    }
    Ok(text)
}
fn pdf_ascii85(raw: &[u8]) -> Option<Vec<u8>> {
    let mut clean: Vec<u8> = raw.iter().copied()
        .filter(|b| !b.is_ascii_whitespace())
        .collect();
    if clean.starts_with(b"<~") { clean.drain(0..2); }
    if clean.ends_with(b"~>") { clean.truncate(clean.len() - 2); }
    let mut out = Vec::new();
    let mut group: Vec<u8> = Vec::new();
    for b in clean {
        if b == b'z' && group.is_empty() {
            out.extend_from_slice(&[0, 0, 0, 0]);
            continue;
        }
        if !(b'!'..=b'u').contains(&b) { return None; }
        group.push(b - b'!');
        if group.len() == 5 {
            let mut value: u32 = 0;
            for digit in &group { value = value * 85 + *digit as u32; }
            out.extend_from_slice(&value.to_be_bytes());
            group.clear();
        }
    }
    if !group.is_empty() {
        if group.len() == 1 { return None; }
        let original = group.len();
        while group.len() < 5 { group.push(84); }
        let mut value: u32 = 0;
        for digit in &group { value = value * 85 + *digit as u32; }
        out.extend_from_slice(&value.to_be_bytes()[..original - 1]);
    }
    Some(out)
}

fn pdf_hex_text(raw: &str) -> Option<String> {
    let clean: String = raw.chars().filter(|c| !c.is_whitespace()).collect();
    if clean.is_empty() || clean.len() % 2 != 0 { return None; }
    let mut bytes = Vec::with_capacity(clean.len() / 2);
    let cs: Vec<char> = clean.chars().collect();
    let mut i = 0;
    while i + 1 < cs.len() {
        let hi = cs[i].to_digit(16)?;
        let lo = cs[i + 1].to_digit(16)?;
        bytes.push((hi * 16 + lo) as u8);
        i += 2;
    }
    if bytes.starts_with(&[0xFE, 0xFF]) {
        let units: Vec<u16> = bytes[2..].chunks_exact(2)
            .map(|p| ((p[0] as u16) << 8) | p[1] as u16).collect();
        return String::from_utf16(&units).ok();
    }
    String::from_utf8(bytes.clone()).ok().or_else(|| Some(bytes.iter().map(|b| *b as char).collect()))
}

fn read_import_text(path: &Path, ext: &str) -> Result<String, CoreError> {
    match ext {
        "md" | "markdown" | "txt" | "json" | "yaml" | "yml" | "csv" => {
            fs::read_to_string(path).map_err(io_err)
        }
        "html" | "htm" => {
            let raw = fs::read_to_string(path).map_err(io_err)?;
            Ok(strip_html(&raw))
        }
        "docx" => docx_text(path),
        "epub" => epub_text(path),
        "pdf" => match pdf_text(path) {
            Ok(text) => Ok(text),
            Err(err) => ocr_text(path, "pdf").map_err(|_| err),
        },
        "png" | "jpg" | "jpeg" => ocr_text(path, ext),
        _ => Err(CoreError::new("NF-IADE-004")
            .with_message(format!("不支持 .{ext}；当前支持 md/txt/json/yaml/csv/html/docx/epub/pdf 与 png/jpg（需 NF_APP_OCR_CMD）"))),
    }
}

/// 外部 OCR 适配器（引擎由作者选型，核心只提供 fail-closed 的调用面）：
/// 命令接收文件路径作为最后一个参数，stdout 输出纯文本；未配置时明确失败，不伪造 OCR。
fn ocr_text(path: &Path, ext: &str) -> Result<String, CoreError> {
    let cmd = std::env::var("NF_APP_OCR_CMD").unwrap_or_default();
    if cmd.trim().is_empty() {
        return Err(CoreError::new("NF-IADE-004").with_message(format!(
            ".{ext} 需要 OCR 引擎：设置 NF_APP_OCR_CMD（命令接收文件路径，stdout 输出文本）；核心不内置 OCR"
        )));
    }
    // 若 NF_APP_OCR_CMD 本身是可执行文件路径（无参），直接 exec（路径含空格也安全）；
    // 否则按 shell 命令行处理，把文件路径作为最后一个参数追加。
    let direct = Path::new(cmd.trim()).is_file();
    let output = if direct {
        std::process::Command::new(cmd.trim()).arg(path).output()
    } else {
        let quoted = path.to_string_lossy().replace('"', "\\\"");
        let line = format!("{} \"{}\"", cmd, quoted);
        if cfg!(windows) {
            std::process::Command::new("cmd").arg("/C").arg(&line).output()
        } else {
            std::process::Command::new("sh").arg("-c").arg(&line).output()
        }
    }
    .map_err(|e| CoreError::new("NF-IADE-005").with_message(format!("OCR 命令启动失败：{e}")))?;
    if !output.status.success() {
        return Err(CoreError::new("NF-IADE-004").with_message("OCR 命令非零退出"));
    }
    let text = String::from_utf8_lossy(&output.stdout).trim().to_string();
    if text.is_empty() {
        return Err(CoreError::new("NF-IADE-004").with_message("OCR 命令无输出"));
    }
    Ok(text)
}

pub fn iade_import_text(req: &Value) -> OpOutcome {
    let home = home_of(req)?;
    let name = req_str(req, "name")?;
    let text = req_str(req, "text")?;
    if text.trim().is_empty() {
        return Err(CoreError::new("NF-IADE-001").with_message("text 不能为空"));
    }
    let at = now(req);
    let id = opt_str(req, "id")?.map(|s| s.to_string()).unwrap_or_else(|| doc_id_for(text));
    let text_digest = sha256_hex(text.as_bytes());
    let mut ws = load_workspace(&home, &at)?;
    if let Some(existing) = find_doc(&ws, &id) {
        if existing["text_digest"].as_str() == Some(&text_digest) {
            let blocks = load_blocks(&home, existing)?;
            return Ok((0, json!({"document": existing, "blocks": blocks, "deduplicated": true})));
        }
        return Err(CoreError::new("NF-IADE-006")
            .with_message(format!("文档 id {id} 已存在且正文不同")));
    }
    atomic_write(&object_path(&home, &text_digest), text.as_bytes())?;
    let blocks = blocks_from_text(&id, text);
    save_blocks(&home, &id, &blocks)?;
    let source = source_for(&id, name, &text_digest, &at);
    let document = document_for(&id, name, &text_digest, &at);
    put_document(&mut ws, source.clone(), document.clone());
    ws["updated_at"] = Value::String(at.clone());
    save_workspace(&home, &ws)?;
    Ok((0, json!({"document": document, "blocks": blocks, "source": source})))
}

pub fn iade_import_file(req: &Value) -> OpOutcome {
    let home = home_of(req)?;
    let path = req_str(req, "path")?;
    let at = now(req);
    let path = PathBuf::from(path.replace('\\', "/"));
    if !path.is_file() {
        return Err(CoreError::new("NF-IADE-005").with_message("文件不存在"));
    }
    let ext = path
        .extension()
        .and_then(|e| e.to_str())
        .unwrap_or("")
        .to_lowercase();
    let text = read_import_text(&path, &ext)?;
    let name = opt_str(req, "name")?.map(|s| s.to_string()).unwrap_or_else(|| {
        path.file_name().and_then(|n| n.to_str()).unwrap_or("import").to_string()
    });
    let mut sub = Map::new();
    sub.insert("home".into(), Value::String(home.to_string_lossy().to_string()));
    sub.insert("name".into(), Value::String(name));
    sub.insert("text".into(), Value::String(text));
    sub.insert("created_at".into(), Value::String(at));
    iade_import_text(&Value::Object(sub))
}

pub fn iade_list(req: &Value) -> OpOutcome {
    let home = home_of(req)?;
    let at = now(req);
    let ws = load_workspace(&home, &at)?;
    Ok((0, json!({
        "workspace": ws["schema"],
        "sources": ws["sources"],
        "documents": ws["documents"],
        "annotations": ws["annotations"]
    })))
}

/// 统一工作台只读投影：IADE 文档/块/标注 + 显式传入的正式模块 → nf-artifact-graph/1。
/// 不写第二份正文；节点只存引用、标签和摘要。include_evidence=false 时跳过标注。
pub fn iade_workbench_graph(req: &Value) -> OpOutcome {
    let home = home_of(req)?;
    let at = now(req);
    let ws = load_workspace(&home, &at)?;
    let include_evidence = opt_bool(req, "include_evidence").unwrap_or(false);
    let mut nodes: Vec<Value> = Vec::new();
    let mut edges: Vec<Value> = Vec::new();

    fn node_id(prefix: &str, raw: &str) -> String {
        let digest = sha256_hex(format!("{prefix}\0{raw}").as_bytes());
        format!("n_{prefix}-{}", &digest[..16])
    }

    /// 从块文本识别「模块」标题：Markdown 标题（# …）或【模块A】括号带。
    fn module_title(text: &str) -> Option<String> {
        let line = text.lines().map(str::trim).find(|l| !l.is_empty())?;
        if let Some(rest) = line.strip_prefix('#') {
            let t = rest.trim_start_matches('#').trim();
            if !t.is_empty() { return Some(t.to_string()); }
        }
        if let Some(open) = line.find('【') {
            if let Some(close) = line[open..].find('】') {
                let t = line[open + '【'.len_utf8()..open + close].trim();
                if !t.is_empty() { return Some(t.to_string()); }
            }
        }
        None
    }

    // 全息统一视图：workspace 根节点（所有对象同属一张图）。
    let workspace_node = node_id("wsp", "workspace");
    nodes.push(json!({
        "id": workspace_node, "type": "workspace", "label": "IADE 工作区",
        "digest": sha256_hex(format!("workspace\0{}", home.display()).as_bytes()), "ref": ""
    }));

    let empty = Vec::new();
    let documents = ws["documents"].as_array().unwrap_or(&empty);
    for doc in documents {
        let doc_id = doc["id"].as_str().unwrap_or("");
        if doc_id.is_empty() { continue; }
        let doc_node = node_id("art", doc_id);
        nodes.push(json!({
            "id": doc_node,
            "type": "artifact",
            "label": doc["name"].as_str().unwrap_or(doc_id),
            "digest": doc["text_digest"].as_str().unwrap_or(""),
            "ref": doc_id
        }));
        edges.push(json!({"from": workspace_node, "to": doc_node, "kind": "contains"}));
        if let Ok(blocks) = load_blocks(&home, doc) {
            let mut current_module: Option<String> = None;
            for block in &blocks {
                let block_id = block["id"].as_str().unwrap_or("");
                if block_id.is_empty() { continue; }
                let block_node = node_id("blk", block_id);
                let text = block["text"].as_str().unwrap_or("");
                let label: String = text.chars().take(80).collect();
                let digest = block["content_digest"].as_str().map(str::to_owned)
                    .unwrap_or_else(|| sha256_hex(text.as_bytes()));
                nodes.push(json!({
                    "id": block_node,
                    "type": "block",
                    "label": if label.is_empty() { block_id } else { label.as_str() },
                    "digest": digest.clone(),
                    "ref": block_id
                }));
                edges.push(json!({"from": doc_node, "to": block_node, "kind": "contains"}));
                // 自动识别文档内模块：标题块（# … / 【模块A】）成为 module 节点，后续块归它 contains。
                if let Some(title) = module_title(text) {
                    let module_node = node_id("mod", &format!("{doc_id}/{block_id}"));
                    nodes.push(json!({
                        "id": module_node, "type": "module", "label": title,
                        "digest": digest, "ref": block_id, "source": "document"
                    }));
                    edges.push(json!({"from": doc_node, "to": module_node, "kind": "contains"}));
                    edges.push(json!({"from": module_node, "to": block_node, "kind": "contains"}));
                    current_module = Some(module_node);
                } else if let Some(module_node) = &current_module {
                    edges.push(json!({"from": module_node, "to": block_node, "kind": "contains"}));
                }
            }
        }
    }

    if include_evidence {
        let annotations = ws["annotations"].as_array().unwrap_or(&empty);
        for annotation in annotations {
            let aid = annotation["id"].as_str().unwrap_or("");
            if aid.is_empty() { continue; }
            let text = annotation["text"].as_str().unwrap_or("");
            let ann_node = node_id("ann", aid);
            nodes.push(json!({
                "id": ann_node,
                "type": "annotation",
                "label": text.chars().take(80).collect::<String>(),
                "digest": sha256_hex(text.as_bytes()),
                "ref": aid
            }));
            let target = annotation["block_id"].as_str().unwrap_or("");
            if !target.is_empty() {
                let target_node = node_id("blk", target);
                if nodes.iter().any(|n| n["id"] == target_node) {
                    edges.push(json!({"from": ann_node, "to": target_node, "kind": "annotates"}));
                }
            }
        }
    }

    if include_evidence {
        let claims = load_claims(&home);
        if let Some(rows) = claims.as_array() {
            for claim in rows {
                let cid = claim["id"].as_str().unwrap_or("");
                if cid.is_empty() { continue; }
                let text = claim["text"].as_str().unwrap_or("");
                let claim_node = node_id("clm", cid);
                nodes.push(json!({
                    "id": claim_node,
                    "type": "claim",
                    "label": text.chars().take(80).collect::<String>(),
                    "digest": sha256_hex(text.as_bytes()),
                    "ref": cid
                }));
                if let Some(block_id) = claim["block_id"].as_str() {
                    let target = node_id("blk", block_id);
                    if nodes.iter().any(|n| n["id"] == target) {
                        edges.push(json!({"from": claim_node, "to": target, "kind": "derived_from"}));
                    }
                }
            }
        }
    }

    if let Some(artifacts) = req.get("artifacts").and_then(|v| v.as_array()) {
        for artifact in artifacts {
            let aid = artifact["id"].as_str().unwrap_or("");
            if aid.is_empty() { continue; }
            let node_type = match artifact["type"].as_str().unwrap_or("artifact") {
                "code" => "code", "dataset" => "dataset", "table" => "table", _ => "artifact"
            };
            nodes.push(json!({
                "id": node_id("artf", aid),
                "type": node_type,
                "label": artifact["label"].as_str().unwrap_or(aid),
                "digest": artifact["digest"].as_str().unwrap_or(""),
                "ref": artifact["ref"].as_str().unwrap_or("")
            }));
        }
    }

    if let Some(modules) = req.get("modules").and_then(|v| v.as_array()) {
        for module in modules {
            let mid = module["id"].as_str().unwrap_or("");
            if mid.is_empty() { continue; }
            let title = module["title"].as_str().unwrap_or(mid);
            let bytes = serde_json::to_vec(module).unwrap_or_default();
            nodes.push(json!({
                "id": node_id("mod", mid),
                "type": "module",
                "label": title,
                "digest": sha256_hex(&bytes),
                "ref": mid
            }));
        }
    }

    // 资产回库节点：<home>/iade/assets/<id>/manifest.json 自动进统一视图，并回连来源文档。
    let mut asset_count = 0usize;
    if let Ok(dir) = fs::read_dir(home.join("iade").join("assets")) {
        let mut manifests: Vec<Value> = Vec::new();
        for entry in dir.flatten() {
            if let Ok(raw) = fs::read(entry.path().join("manifest.json")) {
                if let Ok(m) = serde_json::from_slice::<Value>(&raw) { manifests.push(m); }
            }
        }
        manifests.sort_by(|a, b| a["id"].as_str().cmp(&b["id"].as_str()));
        for m in &manifests {
            let aid = m["id"].as_str().unwrap_or("");
            if aid.is_empty() { continue; }
            let asset_node = node_id("asset", aid);
            nodes.push(json!({
                "id": asset_node, "type": "asset",
                "label": m["title"].as_str().unwrap_or(aid),
                "digest": m["digest"].as_str().unwrap_or(""), "ref": aid
            }));
            asset_count += 1;
            if let Some(sources) = m["source_ids"].as_array() {
                for s in sources {
                    if let Some(sid) = s.as_str() {
                        let dnode = node_id("art", sid);
                        if nodes.iter().any(|n| n["id"] == dnode) {
                            edges.push(json!({"from": asset_node, "to": dnode, "kind": "derived_from"}));
                        }
                    }
                }
            }
        }
    }

    let mut graph = json!({
        "schema": "nf-artifact-graph/1",
        "id": "ag_workbench",
        "revision": 0,
        "nodes": nodes,
        "edges": edges
    });
    let bytes = serde_json::to_vec(&graph).unwrap_or_default();
    graph["digest"] = Value::String(sha256_hex(&bytes));

    // 粒度：同一张图按「工作区 / 产物 / 模块 / 块 / 证据 / 资产」收窄（digest 仍锚全图）。
    let gran = req.get("granularity").and_then(|v| v.as_str()).unwrap_or("all");
    if gran != "all" {
        let level = |t: &str| -> &str {
            match t {
                "workspace" => "workspace", "artifact" | "code" | "dataset" | "table" => "artifact",
                "module" => "module", "block" => "block", "annotation" | "claim" => "evidence",
                "asset" => "asset", _ => "other",
            }
        };
        let kept: Vec<String> = graph["nodes"].as_array().map(|a| a.iter()
            .filter(|n| level(n["type"].as_str().unwrap_or("")) == gran)
            .filter_map(|n| n["id"].as_str().map(str::to_owned)).collect()).unwrap_or_default();
        let keep_nodes: Vec<Value> = graph["nodes"].as_array().map(|a| a.iter()
            .filter(|n| n["id"].as_str().map(|id| kept.iter().any(|k| k == id)).unwrap_or(false))
            .cloned().collect()).unwrap_or_default();
        let keep_edges: Vec<Value> = graph["edges"].as_array().map(|a| a.iter()
            .filter(|e| e["from"].as_str().map(|x| kept.iter().any(|k| k == x)).unwrap_or(false)
                && e["to"].as_str().map(|x| kept.iter().any(|k| k == x)).unwrap_or(false))
            .cloned().collect()).unwrap_or_default();
        graph["nodes"] = Value::Array(keep_nodes);
        graph["edges"] = Value::Array(keep_edges);
    }

    Ok((0, json!({
        "graph": graph,
        "granularity": gran,
        "stats": {
            "documents": documents.len(),
            "assets": asset_count,
            "nodes": graph["nodes"].as_array().map(|a| a.len()).unwrap_or(0),
            "edges": graph["edges"].as_array().map(|a| a.len()).unwrap_or(0)
        }
    })))
}
pub fn iade_claim_create(req: &Value) -> OpOutcome {
    let home = home_of(req)?;
    let doc_id = req_str(req, "document_id")?;
    let block_id = req_str(req, "block_id")?;
    let text = req_str(req, "text")?.trim().to_string();
    if text.is_empty() { return Err(usage("text 不能为空")); }
    let at = now(req);
    let ws = load_workspace(&home, &at)?;
    let doc = find_doc(&ws, doc_id)
        .ok_or_else(|| CoreError::new("NF-IADE-003").with_message("文档不存在"))?;
    let blocks = load_blocks(&home, doc)?;
    if !blocks.iter().any(|b| b["id"].as_str() == Some(block_id)) {
        return Err(CoreError::new("NF-IADE-004").with_message("块不存在"));
    }
    let evidence_refs = req.get("evidence_refs").cloned().unwrap_or_else(|| json!([block_id]));
    if !evidence_refs.is_array() { return Err(usage("evidence_refs 必须是数组")); }
    // NF canonical JSON 禁止浮点；nf-iade-claim 的 confidence 是 0/1 数值，落盘用整数
    //（否则信封序列化会失败，claim-create 永远拿不到结果）。
    let confidence = req.get("confidence")
        .and_then(|v| v.as_i64().or_else(|| v.as_f64().map(|f| f.round() as i64)))
        .unwrap_or(0)
        .clamp(0, 1);
    let id = format!("c_{}", &sha256_hex(format!("{doc_id}\0{block_id}\0{text}\0{at}").as_bytes())[..16]);
    let mut claim = json!({
        "schema": "nf-iade-claim/1",
        "id": id,
        "document_id": doc_id,
        "block_id": block_id,
        "text": text,
        "evidence_refs": evidence_refs,
        "confidence": confidence,
        "status": "candidate",
        "created_at": at
    });
    if let Some(block) = blocks.iter().find(|b| b["id"].as_str() == Some(block_id)) {
        let block_text = block["text"].as_str().unwrap_or("");
        if let Some(byte_pos) = block_text.find(text.as_str()) {
            let start = block_text[..byte_pos].chars().count();
            let end = start + text.chars().count();
            claim["span"] = json!([start, end]);
            let chars: Vec<char> = block_text.chars().collect();
            let mut sentence_start = start;
            while sentence_start > 0 && !matches!(chars[sentence_start - 1], '。' | '！' | '？' | '.' | '!' | '?' | '\u{000A}') {
                sentence_start -= 1;
            }
            let mut sentence_end = end;
            while sentence_end < chars.len() && !matches!(chars[sentence_end], '。' | '！' | '？' | '.' | '!' | '?' | '\u{000A}') {
                sentence_end += 1;
            }
            if sentence_end < chars.len() { sentence_end += 1; }
            let sentence: String = chars[sentence_start..sentence_end].iter().collect();
            claim["sentence"] = json!(sentence.trim());
            claim["sentence_span"] = json!([sentence_start, sentence_end]);
        }
    }
    let issues = validate("nf-iade-claim", &claim);
    if !issues.is_empty() {
        return Err(CoreError::new("NF-IADE-001").with_message(format!("claim 不合 schema: {issues:?}")));
    }
    let mut claims = load_claims(&home);
    claims.as_array_mut().unwrap().push(claim.clone());
    save_claims(&home, &claims)?;
    Ok((0, json!({"claim": claim})))
}

pub fn iade_claim_list(req: &Value) -> OpOutcome {
    let home = home_of(req)?;
    let filter = opt_str(req, "document_id")?;
    let claims = load_claims(&home);
    let rows: Vec<Value> = claims.as_array().map(|a| a.iter()
        .filter(|c| filter.is_none() || c["document_id"].as_str() == filter)
        .cloned().collect()).unwrap_or_default();
    Ok((0, json!({"claims": rows})))
}

pub fn iade_claim_update(req: &Value) -> OpOutcome {
    let home = home_of(req)?;
    let id = req_str(req, "id")?;
    let mut claims = load_claims(&home);
    let rows = claims.as_array_mut().ok_or_else(|| CoreError::new("NF-IADE-001").with_message("claims 不是数组"))?;
    let claim = rows.iter_mut().find(|c| c["id"].as_str() == Some(id))
        .ok_or_else(|| CoreError::new("NF-IADE-003").with_message("claim 不存在"))?;
    if let Some(text) = req.get("text").and_then(|v| v.as_str()) {
        if text.trim().is_empty() { return Err(usage("text 不能为空")); }
        claim["text"] = json!(text);
    }
    if let Some(status) = req.get("status").and_then(|v| v.as_str()) {
        if !["candidate", "supported", "disputed", "rejected"].contains(&status) {
            return Err(usage("status 非法"));
        }
        claim["status"] = json!(status);
    }
    if let Some(refs) = req.get("evidence_refs") {
        if !refs.is_array() { return Err(usage("evidence_refs 必须是数组")); }
        claim["evidence_refs"] = refs.clone();
    }
    if let Some(conf) = req.get("confidence").and_then(|v| v.as_i64().or_else(|| v.as_f64().map(|f| f.round() as i64))) {
        claim["confidence"] = json!(conf.clamp(0, 1));
    }
    let issues = validate("nf-iade-claim", claim);
    if !issues.is_empty() {
        return Err(CoreError::new("NF-IADE-001").with_message(format!("claim 不合 schema: {issues:?}")));
    }
    let updated = claim.clone();
    save_claims(&home, &claims)?;
    Ok((0, json!({"claim": updated})))
}

pub fn iade_open(req: &Value) -> OpOutcome {
    let home = home_of(req)?;
    let id = req_str(req, "document_id")?;
    let at = now(req);
    let ws = load_workspace(&home, &at)?;
    let doc = find_doc(&ws, id)
        .ok_or_else(|| CoreError::new("NF-IADE-003").with_message("文档不存在"))?;
    let source = find_source(&ws, doc["source_id"].as_str().unwrap_or(id));
    let blocks = load_blocks(&home, doc)?;
    let reviews = load_reviews(&home);
    let annotations = ws["annotations"]
        .as_array()
        .map(|rows| rows.iter().filter(|a| a["document_id"].as_str() == Some(id)).map(|a| with_review_status(a.clone(), &reviews)).collect::<Vec<_>>())
        .unwrap_or_default();
    Ok((0, json!({
        "document": doc,
        "source": source,
        "blocks": blocks,
        "annotations": annotations
    })))
}

pub fn iade_annotations(req: &Value) -> OpOutcome {
    let home = home_of(req)?;
    let id = req_str(req, "document_id")?;
    let at = now(req);
    let ws = load_workspace(&home, &at)?;
    if find_doc(&ws, id).is_none() {
        return Err(CoreError::new("NF-IADE-003").with_message("文档不存在"));
    }
    let reviews = load_reviews(&home);
    let rows: Vec<Value> = ws["annotations"]
        .as_array()
        .map(|arr| arr.iter().filter(|a| a["document_id"].as_str() == Some(id)).map(|a| with_review_status(a.clone(), &reviews)).collect())
        .unwrap_or_default();
    Ok((0, json!({"document_id": id, "annotations": rows})))
}

pub fn iade_annotate(req: &Value) -> OpOutcome {
    let home = home_of(req)?;
    let doc_id = req_str(req, "document_id")?;
    let block_id = req_str(req, "block_id")?;
    let text = req_str(req, "text")?;
    if text.trim().is_empty() {
        return Err(CoreError::new("NF-IADE-001").with_message("标注 text 不能为空"));
    }
    let at = now(req);
    let kind = opt_str(req, "kind")?.unwrap_or("evidence");
    let id = opt_str(req, "id")?.map(|s| s.to_string()).unwrap_or_else(|| {
        format!("a_{}", &sha256_hex(format!("{doc_id}\0{block_id}\0{text}\0{at}").as_bytes())[..12])
    });
    let mut ws = load_workspace(&home, &at)?;
    let doc = find_doc(&ws, doc_id)
        .ok_or_else(|| CoreError::new("NF-IADE-003").with_message("文档不存在"))?;
    let blocks = load_blocks(&home, doc)?;
    if !blocks.iter().any(|b| b["id"].as_str() == Some(block_id)) {
        return Err(CoreError::new("NF-IADE-003").with_message("块不存在"));
    }
    if ws["annotations"]
        .as_array()
        .map(|a| a.iter().any(|x| x["id"].as_str() == Some(&id)))
        .unwrap_or(false)
    {
        return Err(CoreError::new("NF-IADE-006").with_message("标注 id 已存在"));
    }
    let workspace_annotation = json!({
        "id": id,
        "document_id": doc_id,
        "block_id": block_id,
        "kind": kind,
        "text": text,
        "created_at": at
    });
    let public_annotation = json!({
        "schema": "nf-iade-annotation/1",
        "id": id,
        "document_id": doc_id,
        "block_id": block_id,
        "kind": kind,
        "text": text,
        "status": "candidate",
        "created_at": at
    });
    validate_annotation(&public_annotation)?;
    array_mut(&mut ws, "annotations").push(workspace_annotation);
    ws["updated_at"] = Value::String(at);
    save_workspace(&home, &ws)?;
    Ok((0, json!({"annotation": public_annotation})))
}

pub fn iade_update_annotation(req: &Value) -> OpOutcome {
    let home = home_of(req)?;
    let id = req_str(req, "id")?;
    let text = opt_str(req, "text")?;
    let kind = opt_str(req, "kind")?;
    if text.is_none() && kind.is_none() {
        return Err(CoreError::new("NF-IADE-001").with_message("至少提供 text 或 kind"));
    }
    let at = now(req);
    let mut ws = load_workspace(&home, &at)?;
    let annotations = array_mut(&mut ws, "annotations");
    let row = annotations
        .iter_mut()
        .find(|a| a["id"].as_str() == Some(id))
        .ok_or_else(|| CoreError::new("NF-IADE-003").with_message("标注不存在"))?;
    if let Some(text) = text {
        if text.trim().is_empty() {
            return Err(CoreError::new("NF-IADE-001").with_message("text 不能为空"));
        }
        row["text"] = Value::String(text.to_string());
    }
    if let Some(kind) = kind {
        row["kind"] = Value::String(kind.to_string());
    }
    let public_annotation = json!({
        "schema": "nf-iade-annotation/1",
        "id": row["id"],
        "document_id": row["document_id"],
        "block_id": row["block_id"],
        "kind": row["kind"],
        "text": row["text"],
        "status": "candidate",
        "created_at": row["created_at"]
    });
    validate_annotation(&public_annotation)?;
    ws["updated_at"] = Value::String(at);
    save_workspace(&home, &ws)?;
    Ok((0, json!({"annotation": public_annotation})))
}

pub fn iade_delete_annotation(req: &Value) -> OpOutcome {
    let home = home_of(req)?;
    let id = req_str(req, "id")?;
    let at = now(req);
    let mut ws = load_workspace(&home, &at)?;
    let before = ws["annotations"].as_array().map(|a| a.len()).unwrap_or(0);
    array_mut(&mut ws, "annotations").retain(|a| a["id"].as_str() != Some(id));
    let after = ws["annotations"].as_array().map(|a| a.len()).unwrap_or(0);
    if before == after {
        return Err(CoreError::new("NF-IADE-003").with_message("标注不存在"));
    }
    ws["updated_at"] = Value::String(at);
    save_workspace(&home, &ws)?;
    Ok((0, json!({"deleted": id})))
}

pub fn iade_update_block(req: &Value) -> OpOutcome {
    let home = home_of(req)?;
    let doc_id = req_str(req, "document_id")?;
    let block_id = req_str(req, "block_id")?;
    let text = req_str(req, "text")?;
    let at = now(req);
    let mut ws = load_workspace(&home, &at)?;
    let doc = find_doc(&ws, doc_id)
        .ok_or_else(|| CoreError::new("NF-IADE-003").with_message("文档不存在"))?
        .clone();
    let mut blocks = load_blocks(&home, &doc)?;
    let block = blocks
        .iter_mut()
        .find(|b| b["id"].as_str() == Some(block_id))
        .ok_or_else(|| CoreError::new("NF-IADE-003").with_message("块不存在"))?;
    block["text"] = Value::String(text.to_string());
    block["content_digest"] = Value::String(sha256_hex(text.as_bytes()));
    let (digest, rendered) = text_digest_of_blocks(&blocks);
    save_blocks(&home, doc_id, &blocks)?;
    atomic_write(&object_path(&home, &digest), rendered.as_bytes())?;
    if let Some(d) = array_mut(&mut ws, "documents").iter_mut().find(|d| d["id"].as_str() == Some(doc_id)) {
        d["text_digest"] = Value::String(digest);
    }
    ws["updated_at"] = Value::String(at);
    save_workspace(&home, &ws)?;
    Ok((0, json!({"document_id": doc_id, "blocks": blocks})))
}

/// 文档改名：只改 workspace.documents[].name（图上的 artifact 标签随之变化）。
pub fn iade_rename_document(req: &Value) -> OpOutcome {
    let home = home_of(req)?;
    let doc_id = req_str(req, "document_id")?;
    let name = req_str(req, "name")?.trim().to_string();
    if name.is_empty() { return Err(usage("name 不能为空")); }
    let at = now(req);
    let mut ws = load_workspace(&home, &at)?;
    let doc = array_mut(&mut ws, "documents")
        .iter_mut()
        .find(|d| d["id"].as_str() == Some(doc_id))
        .ok_or_else(|| CoreError::new("NF-IADE-003").with_message("文档不存在"))?;
    doc["name"] = Value::String(name.clone());
    ws["updated_at"] = Value::String(at);
    save_workspace(&home, &ws)?;
    Ok((0, json!({"document_id": doc_id, "name": name})))
}

pub fn iade_search(req: &Value) -> OpOutcome {
    let home = home_of(req)?;
    let q = req_str(req, "query")?.to_lowercase();
    let field = req.get("field").and_then(|v| v.as_str()).unwrap_or("all");
    let sort = req.get("sort").and_then(|v| v.as_str()).unwrap_or("default");
    if q.trim().is_empty() {
        return Ok((0, json!({"query": q, "hits": [], "total": 0, "limit": 200, "offset": 0})));
    }
    let limit = req.get("limit").and_then(|v| v.as_u64()).unwrap_or(200).clamp(1, 1000) as usize;
    let offset = req.get("offset").and_then(|v| v.as_u64()).unwrap_or(0) as usize;
    let at = now(req);
    let ws = load_workspace(&home, &at)?;
    let mut hits = Vec::new();
    for doc in ws["documents"].as_array().cloned().unwrap_or_default() {
        let blocks = load_blocks(&home, &doc)?;
        let name_match = doc["name"].as_str().unwrap_or("").to_lowercase().contains(&q);
        for b in blocks {
            let text = b["text"].as_str().unwrap_or("");
            let text_match = text.to_lowercase().contains(&q);
            let matched = match field {
                "title" => name_match,
                "text" => text_match,
                _ => name_match || text_match,
            };
            if matched {
                hits.push(json!({
                    "document_id": doc["id"],
                    "name": doc["name"],
                    "block_id": b["id"],
                    "kind": b["kind"],
                    "text": text
                }));
            }
        }
    }
    if sort == "title" {
        hits.sort_by_key(|h| h["name"].as_str().unwrap_or("").to_lowercase());
    }
    let total = hits.len();
    let page: Vec<Value> = hits.into_iter().skip(offset).take(limit).collect();
    Ok((0, json!({"query": q, "hits": page, "total": total, "limit": limit, "offset": offset})))
}

fn collect_files(root: &Path, rel: &str, out: &mut Vec<(String, Vec<u8>)>) -> Result<(), CoreError> {
    let dir = root.join(rel);
    let mut entries: Vec<_> = fs::read_dir(&dir)
        .map_err(io_err)?
        .filter_map(|e| e.ok())
        .collect();
    entries.sort_by_key(|e| e.file_name());
    for entry in entries {
        let name = entry.file_name().to_string_lossy().to_string();
        let child_rel = if rel.is_empty() { name.clone() } else { format!("{rel}/{name}") };
        let path = entry.path();
        if path.is_dir() {
            collect_files(root, &child_rel, out)?;
        } else if path.is_file() {
            let bytes = fs::read(&path).map_err(io_err)?;
            out.push((child_rel, bytes));
        }
    }
    Ok(())
}

fn tree_digest(files: &[(String, Vec<u8>)]) -> String {
    let mut text = String::new();
    for (path, bytes) in files {
        text.push_str(path);
        text.push('\0');
        text.push_str(&sha256_hex(bytes));
        text.push('\n');
    }
    sha256_hex(text.as_bytes())
}

pub fn iade_backup(req: &Value) -> OpOutcome {
    let home = home_of(req)?;
    let out_path = req_str(req, "out_path")?;
    let at = now(req);
    let root = home.join("iade");
    if !root.is_dir() {
        return Err(CoreError::new("NF-IADE-005").with_message("IADE 工作区不存在"));
    }
    let mut files = Vec::new();
    collect_files(&root, "", &mut files)?;
    files.sort_by(|a, b| a.0.cmp(&b.0));
    if files.is_empty() {
        return Err(CoreError::new("NF-IADE-005").with_message("IADE 工作区为空"));
    }
    let tree = tree_digest(&files);
    let manifest = json!({
        "schema": "nf-backup/1",
        "created_at": at,
        "tree": tree,
        "files": files.iter().map(|(p, b)| json!({"path": p, "sha256": sha256_hex(b)})).collect::<Vec<_>>()
    });
    let issues = validate("nf-backup", &manifest);
    if let Some(first) = issues.first() {
        return Err(CoreError::new("NF-IADE-002")
            .with_message(format!("backup manifest 非法: {}", first.message)));
    }
    let mut entries: Vec<(String, Vec<u8>)> = vec![(
        "manifest.json".to_string(),
        serde_json::to_vec_pretty(&manifest)
            .map_err(|e| CoreError::new("NF-IADE-002").with_message(e.to_string()))?,
    )];
    for (p, b) in &files {
        entries.push((format!("iade/{p}"), b.clone()));
    }
    entries.sort_by(|a, b| a.0.cmp(&b.0));
    let bytes = crate::zipsec::zip_bytes(&entries)?;
    let out = PathBuf::from(out_path);
    crate::fsutil::write_bytes(&out, &bytes)?;
    Ok((0, json!({
        "archive": out.to_string_lossy(),
        "tree": tree,
        "files": manifest["files"],
        "bytes": bytes.len()
    })))
}

pub fn iade_restore(req: &Value) -> OpOutcome {
    let home = home_of(req)?;
    if !req.get("confirm").and_then(|v| v.as_bool()).unwrap_or(false) {
        return Err(CoreError::new("NF-IADE-001")
            .with_message("restore 需要 confirm=true（会替换当前 iade 目录）"));
    }
    let archive = req_str(req, "archive")?;
    let entries = crate::zipsec::read_zip(Path::new(archive))?;
    let manifest_entry = entries
        .iter()
        .find(|e| e.name == "manifest.json")
        .ok_or_else(|| CoreError::new("NF-IADE-002").with_message("备份缺 manifest.json"))?;
    let manifest: Value = serde_json::from_slice(&manifest_entry.data)
        .map_err(|e| CoreError::new("NF-IADE-002").with_message(format!("manifest 非法: {e}")))?;
    if validate("nf-backup", &manifest).first().is_some() {
        return Err(CoreError::new("NF-IADE-002").with_message("manifest 不是 nf-backup/1"));
    }
    let expected_tree = manifest["tree"].as_str().unwrap_or("");
    let tmp = home.join(format!(".iade-restore-{}", &sha256_hex(archive.as_bytes())[..8]));
    if tmp.exists() {
        fs::remove_dir_all(&tmp).map_err(io_err)?;
    }
    let mut restored: Vec<(String, Vec<u8>)> = Vec::new();
    for entry in &entries {
        if entry.name == "manifest.json" {
            continue;
        }
        if !entry.name.starts_with("iade/") {
            let _ = fs::remove_dir_all(&tmp);
            return Err(CoreError::new("NF-IADE-002")
                .with_message(format!("备份含非法路径：{}", entry.name)));
        }
        let rel = entry.name.trim_start_matches("iade/");
        if crate::fsutil::validate_rel_path(rel).is_err() {
            let _ = fs::remove_dir_all(&tmp);
            return Err(CoreError::new("NF-IADE-002")
                .with_message(format!("备份含非法相对路径：{rel}")));
        }
        let dest = tmp.join("iade").join(rel);
        crate::fsutil::write_bytes(&dest, &entry.data)?;
        restored.push((rel.to_string(), entry.data.clone()));
    }
    restored.sort_by(|a, b| a.0.cmp(&b.0));
    if tree_digest(&restored) != expected_tree {
        let _ = fs::remove_dir_all(&tmp);
        return Err(CoreError::new("NF-IADE-002").with_message("备份摘要不符"));
    }
    let ws_path = tmp.join("iade").join("workspace.json");
    let ws_text = fs::read_to_string(&ws_path).map_err(io_err)?;
    let ws: Value = serde_json::from_str(&ws_text)
        .map_err(|e| CoreError::new("NF-IADE-002").with_message(format!("workspace 非法: {e}")))?;
    if ws.get("schema").and_then(|v| v.as_str()) != Some(WS_SCHEMA) {
        let _ = fs::remove_dir_all(&tmp);
        return Err(CoreError::new("NF-IADE-002").with_message("备份 workspace schema 不符"));
    }
    let current = home.join("iade");
    let old = home.join(format!(".iade-before-{}", &sha256_hex(archive.as_bytes())[..8]));
    if old.exists() {
        fs::remove_dir_all(&old).map_err(io_err)?;
    }
    if current.exists() {
        fs::rename(&current, &old).map_err(io_err)?;
    }
    if let Err(e) = fs::rename(tmp.join("iade"), &current) {
        if old.exists() {
            let _ = fs::rename(&old, &current);
        }
        let _ = fs::remove_dir_all(&tmp);
        return Err(io_err(e));
    }
    let _ = fs::remove_dir_all(&old);
    let _ = fs::remove_dir_all(&tmp);
    Ok((0, json!({"restored": true, "tree": expected_tree, "files": restored.len()})))
}

fn sync_bundle(home: &Path, at: &str) -> Result<Value, CoreError> {
    let ws = load_workspace(home, at)?;
    let mut docs = Vec::new();
    for doc in ws["documents"].as_array().cloned().unwrap_or_default() {
        let id = doc["id"].as_str().unwrap_or("");
        let blocks = load_blocks(home, &doc)?;
        let annotations: Vec<Value> = ws["annotations"]
            .as_array()
            .map(|a| a.iter().filter(|x| x["document_id"].as_str() == Some(id)).cloned().collect())
            .unwrap_or_default();
        let source = find_source(&ws, doc["source_id"].as_str().unwrap_or(id)).cloned();
        docs.push(json!({
            "document": doc,
            "source": source,
            "blocks": blocks,
            "annotations": annotations
        }));
    }
    Ok(json!({
        "schema": "nf-iade-sync/1",
        "exported_at": at,
        "documents": docs
    }))
}

pub fn iade_sync_export(req: &Value) -> OpOutcome {
    let home = home_of(req)?;
    let at = now(req);
    let out_path = req_str(req, "out_path")?;
    let bundle = sync_bundle(&home, &at)?;
    let bytes = serde_json::to_vec_pretty(&bundle)
        .map_err(|e| CoreError::new("NF-IADE-002").with_message(e.to_string()))?;
    let out = PathBuf::from(out_path);
    crate::fsutil::write_bytes(&out, &bytes)?;
    Ok((0, json!({
        "path": out.to_string_lossy(),
        "documents": bundle["documents"].as_array().map(|a| a.len()).unwrap_or(0),
        "bytes": bytes.len(),
        "digest": sha256_hex(&bytes)
    })))
}

pub fn iade_sync_import(req: &Value) -> OpOutcome {
    let home = home_of(req)?;
    let path = req_str(req, "path")?;
    let at = now(req);
    let raw = fs::read(Path::new(path)).map_err(io_err)?;
    let bundle: Value = serde_json::from_slice(&raw)
        .map_err(|e| CoreError::new("NF-IADE-002").with_message(format!("sync 包非法: {e}")))?;
    if bundle.get("schema").and_then(|v| v.as_str()) != Some("nf-iade-sync/1") {
        return Err(CoreError::new("NF-IADE-002").with_message("sync schema 不是 nf-iade-sync/1"));
    }
    let docs = bundle["documents"].as_array().cloned().unwrap_or_default();
    if docs.is_empty() {
        return Ok((0, json!({"imported": 0, "skipped": 0, "overwritten": 0, "conflicts": []})));
    }
    let conflict_mode = opt_str(req, "conflict")?.unwrap_or("skip");
    if conflict_mode != "skip" && conflict_mode != "overwrite" {
        return Err(CoreError::new("NF-IADE-001")
            .with_message("conflict 只能是 skip 或 overwrite"));
    }
    let mut ws = load_workspace(&home, &at)?;
    let mut imported = 0usize;
    let mut skipped = 0usize;
    let mut overwritten = 0usize;
    let mut conflicts = Vec::new();
    for item in docs {
        let doc = match item.get("document") {
            Some(Value::Object(m)) => Value::Object(m.clone()),
            _ => {
                conflicts.push(json!({"reason": "document 缺失"}));
                continue;
            }
        };
        let id = doc["id"].as_str().unwrap_or("").to_string();
        if id.is_empty() {
            conflicts.push(json!({"reason": "document.id 缺失"}));
            continue;
        }
        let blocks = item["blocks"].as_array().cloned().unwrap_or_default();
        if blocks.is_empty() {
            conflicts.push(json!({"document_id": id, "reason": "blocks 为空"}));
            continue;
        }
        let (digest, text) = text_digest_of_blocks(&blocks);
        let existing = find_doc(&ws, &id).cloned();
        if let Some(existing) = &existing {
            if existing["text_digest"].as_str() != Some(&digest) {
                if conflict_mode == "skip" {
                    conflicts.push(json!({"document_id": id, "reason": "正文摘要不同；不覆盖本地"}));
                    skipped += 1;
                    continue;
                }
                overwritten += 1;
            }
        }
        atomic_write(&object_path(&home, &digest), text.as_bytes())?;
        save_blocks(&home, &id, &blocks)?;
        if existing.is_some() {
            if let Some(d) = array_mut(&mut ws, "documents").iter_mut().find(|d| d["id"].as_str() == Some(&id)) {
                d["text_digest"] = Value::String(digest.clone());
            }
        }
        if existing.is_none() {
            let source = item.get("source").cloned().filter(|v| v.is_object()).unwrap_or_else(|| {
                source_for(&id, doc["name"].as_str().unwrap_or("sync"), &digest, &at)
            });
            put_document(&mut ws, source, doc.clone());
            imported += 1;
        }
        let mut added = 0usize;
        for annotation in item["annotations"].as_array().cloned().unwrap_or_default() {
            let aid = match annotation["id"].as_str() {
                Some(v) => v.to_string(),
                None => continue,
            };
            if ws["annotations"].as_array().map(|a| a.iter().any(|x| x["id"].as_str() == Some(&aid))).unwrap_or(false) {
                continue;
            }
            let mut clean = annotation.clone();
            if clean.get("schema").is_some() { clean["schema"] = Value::String("nf-iade-annotation/1".into()); }
            if clean.get("status").is_some() { clean["status"] = Value::String("candidate".into()); }
            let public_annotation = json!({
                "schema": "nf-iade-annotation/1",
                "id": aid,
                "document_id": clean["document_id"].clone(),
                "block_id": clean["block_id"].clone(),
                "kind": clean["kind"].clone(),
                "text": clean["text"].clone(),
                "status": "candidate",
                "created_at": clean["created_at"].clone()
            });
            if validate_annotation(&public_annotation).is_err() {
                conflicts.push(json!({"document_id": id, "annotation_id": aid, "reason": "标注非法"}));
                continue;
            }
            array_mut(&mut ws, "annotations").push(json!({
                "id": public_annotation["id"],
                "document_id": public_annotation["document_id"],
                "block_id": public_annotation["block_id"],
                "kind": public_annotation["kind"],
                "text": public_annotation["text"],
                "created_at": public_annotation["created_at"]
            }));
            added += 1;
        }
        if existing.is_some() && added == 0 {
            skipped += 1;
        }
    }
    ws["updated_at"] = Value::String(at);
    save_workspace(&home, &ws)?;
    Ok((0, json!({"imported": imported, "skipped": skipped, "overwritten": overwritten, "conflicts": conflicts})))
}

const B64: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";

fn b64_encode(data: &[u8]) -> String {
    let mut out = String::new();
    for chunk in data.chunks(3) {
        let b0 = chunk[0] as u32;
        let b1 = *chunk.get(1).unwrap_or(&0) as u32;
        let b2 = *chunk.get(2).unwrap_or(&0) as u32;
        let n = (b0 << 16) | (b1 << 8) | b2;
        out.push(B64[((n >> 18) & 63) as usize] as char);
        out.push(B64[((n >> 12) & 63) as usize] as char);
        out.push(if chunk.len() > 1 { B64[((n >> 6) & 63) as usize] as char } else { '=' });
        out.push(if chunk.len() > 2 { B64[(n & 63) as usize] as char } else { '=' });
    }
    out
}

fn b64_decode(s: &str) -> Result<Vec<u8>, CoreError> {
    let mut out = Vec::new();
    let mut buf = 0u32;
    let mut bits = 0u32;
    for c in s.bytes() {
        if c == b'=' || c.is_ascii_whitespace() {
            continue;
        }
        let v = match c {
            b'A'..=b'Z' => c - b'A',
            b'a'..=b'z' => c - b'a' + 26,
            b'0'..=b'9' => c - b'0' + 52,
            b'+' => 62,
            b'/' => 63,
            _ => return Err(CoreError::new("NF-IADE-001").with_message("签名不是合法 base64")),
        } as u32;
        buf = (buf << 6) | v;
        bits += 6;
        if bits >= 8 {
            bits -= 8;
            out.push((buf >> bits) as u8);
            buf &= (1 << bits) - 1;
        }
    }
    Ok(out)
}

fn der_private(seed: &[u8; 32]) -> Vec<u8> {
    let mut out = vec![0x30, 0x2e, 0x02, 0x01, 0x00, 0x30, 0x05, 0x06, 0x03, 0x2b, 0x65, 0x70, 0x04, 0x22, 0x04, 0x20];
    out.extend_from_slice(seed);
    out
}

fn der_public(pk: &[u8; 32]) -> Vec<u8> {
    let mut out = vec![0x30, 0x2a, 0x30, 0x05, 0x06, 0x03, 0x2b, 0x65, 0x70, 0x03, 0x21, 0x00];
    out.extend_from_slice(pk);
    out
}

fn receipt_keypair(home: &Path) -> Result<ed25519_compact::KeyPair, CoreError> {
    let key_dir = home.join("iade").join("keys");
    fs::create_dir_all(&key_dir).map_err(io_err)?;
    let private = key_dir.join("ed25519-private.pk8");
    let public = key_dir.join("ed25519-public.x509");
    let mut seed = [0u8; 32];
    if private.is_file() {
        let bytes = fs::read(&private).map_err(io_err)?;
        if bytes.len() < 32 {
            return Err(CoreError::new("NF-IADE-005").with_message("私钥文件过短"));
        }
        seed.copy_from_slice(&bytes[bytes.len() - 32..]);
        if seed.iter().all(|b| *b == 0) {
            return Err(CoreError::new("NF-IADE-005").with_message("私钥种子不能全零"));
        }
    } else {
        use rand::RngCore;
        rand::rngs::OsRng.fill_bytes(&mut seed);
        if seed.iter().all(|b| *b == 0) { seed[0] = 1; }
        fs::write(&private, der_private(&seed)).map_err(io_err)?;
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let _ = fs::set_permissions(&private, fs::Permissions::from_mode(0o600));
        }
    }
    let kp = ed25519_compact::KeyPair::from_seed(ed25519_compact::Seed::new(seed));
    if !public.is_file() {
        fs::write(&public, der_public(&kp.pk)).map_err(io_err)?;
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let _ = fs::set_permissions(&public, fs::Permissions::from_mode(0o644));
        }
    }
    Ok(kp)
}

/// 只读派生本机公钥：验签路径不得生成/落盘密钥（nf-tools 把 verify 标为 side_effect=none）。
fn receipt_public_key(home: &Path) -> Result<ed25519_compact::PublicKey, CoreError> {
    let private = home.join("iade").join("keys").join("ed25519-private.pk8");
    if !private.is_file() {
        return Err(CoreError::new("NF-IADE-007")
            .with_message("本机没有回执密钥：先在本机创建回执再验签；验签不生成密钥"));
    }
    let bytes = fs::read(&private).map_err(io_err)?;
    if bytes.len() < 32 {
        return Err(CoreError::new("NF-IADE-005").with_message("私钥文件过短"));
    }
    let mut seed = [0u8; 32];
    seed.copy_from_slice(&bytes[bytes.len() - 32..]);
    if seed.iter().all(|b| *b == 0) {
        return Err(CoreError::new("NF-IADE-005").with_message("私钥种子不能全零"));
    }
    Ok(ed25519_compact::KeyPair::from_seed(ed25519_compact::Seed::new(seed)).pk)
}

fn receipt_signing_text(receipt: &Value) -> String {
    ["schema", "id", "subject_digest", "operation", "actor", "created_at", "payload_digest"]
        .iter()
        .map(|k| receipt.get(*k).and_then(|v| v.as_str()).unwrap_or(""))
        .collect::<Vec<_>>()
        .join("\n")
}

/// SR-05：优先用回执自带的签名公钥验签，使历史回执不依赖当前本机私钥；
/// 公钥必须能解析为 SPKI DER 且指纹一致。旧回执没有 public_key 时仍回退本机公钥。
fn receipt_verify_public_key(
    home: &Path,
    receipt: &Value,
) -> Result<ed25519_compact::PublicKey, CoreError> {
    let declared_fp = receipt.get("key_fingerprint").and_then(|v| v.as_str()).unwrap_or("");
    if let Some(public_b64) = receipt.get("public_key").and_then(|v| v.as_str()).filter(|s| !s.is_empty()) {
        let der = b64_decode(public_b64)
            .map_err(|_| CoreError::new("NF-IADE-007").with_message("回执 public_key 不是合法 base64"))?;
        const PREFIX: [u8; 12] = [0x30, 0x2a, 0x30, 0x05, 0x06, 0x03, 0x2b, 0x65, 0x70, 0x03, 0x21, 0x00];
        if der.len() != 44 || der[..12] != PREFIX {
            return Err(CoreError::new("NF-IADE-007").with_message("回执 public_key 不是 Ed25519 SPKI DER"));
        }
        let raw = &der[12..];
        if !declared_fp.is_empty() && declared_fp != sha256_hex(raw) {
            return Err(CoreError::new("NF-IADE-007").with_message("key_fingerprint 与 public_key 不匹配"));
        }
        let pk = ed25519_compact::PublicKey::from_slice(raw)
            .map_err(|_| CoreError::new("NF-IADE-007").with_message("回执 public_key 非法"))?;
        return Ok(pk);
    }
    let local = receipt_public_key(home)?;
    if !declared_fp.is_empty() && declared_fp != sha256_hex(local.as_ref()) {
        return Err(CoreError::new("NF-IADE-007")
            .with_message("回执缺少 public_key，且 key_fingerprint 不是本机当前钥匙"));
    }
    Ok(local)
}

pub fn iade_receipt_create(req: &Value) -> OpOutcome {
    let home = home_of(req)?;
    let subject = req_str(req, "subject_digest")?;
    if subject.len() != 64 || !subject.bytes().all(|b| b.is_ascii_hexdigit()) {
        return Err(CoreError::new("NF-IADE-001").with_message("subject_digest 必须是 64 hex"));
    }
    let operation = req_str(req, "operation")?;
    let actor = req_str(req, "actor")?;
    if operation.trim().is_empty() || actor.trim().is_empty() {
        return Err(CoreError::new("NF-IADE-001").with_message("operation/actor 不能为空"));
    }
    let at = now(req);
    let kp = receipt_keypair(&home)?;
    let payload_digest = sha256_hex(format!("{subject}\n{operation}\n{actor}").as_bytes());
    let id = format!("r_{}", &sha256_hex(format!("{subject}\n{operation}\n{actor}\n{at}").as_bytes())[..32]);
    let mut receipt = json!({
        "schema": "nf-iade-receipt/1",
        "id": id,
        "subject_digest": subject,
        "operation": operation,
        "actor": actor,
        "created_at": at,
        "payload_digest": payload_digest
    });
    let text = receipt_signing_text(&receipt);
    let sig = kp.sk.sign(text.as_bytes(), None);
    receipt["signature"] = Value::String(b64_encode(sig.as_ref()));
    // SR-05：自描述签名钥匙（不参与 signing text），历史回执可在换钥后独立验签。
    receipt["public_key"] = Value::String(b64_encode(&der_public(&kp.pk)));
    receipt["key_fingerprint"] = Value::String(sha256_hex(kp.pk.as_ref()));
    let dir = home.join("iade").join("receipts");
    fs::create_dir_all(&dir).map_err(io_err)?;
    let path = dir.join(format!("{}.json", receipt["id"].as_str().unwrap_or("receipt")));
    let bytes = serde_json::to_vec_pretty(&receipt)
        .map_err(|e| CoreError::new("NF-IADE-002").with_message(e.to_string()))?;
    atomic_write(&path, &bytes)?;
    Ok((0, json!({"receipt": receipt, "path": path.to_string_lossy()})))
}

pub fn iade_receipt_verify(req: &Value) -> OpOutcome {
    let home = home_of(req)?;
    let receipt = match req.get("receipt") {
        Some(Value::Object(m)) => Value::Object(m.clone()),
        _ => return Err(CoreError::new("NF-IADE-001").with_message("缺 receipt object")),
    };
    if receipt.get("schema").and_then(|v| v.as_str()) != Some("nf-iade-receipt/1") {
        return Err(CoreError::new("NF-IADE-002").with_message("receipt schema 不符"));
    }
    let subject = receipt.get("subject_digest").and_then(|v| v.as_str()).unwrap_or("");
    let operation = receipt.get("operation").and_then(|v| v.as_str()).unwrap_or("");
    let actor = receipt.get("actor").and_then(|v| v.as_str()).unwrap_or("");
    let expected = receipt.get("payload_digest").and_then(|v| v.as_str()).unwrap_or("");
    let actual = sha256_hex(format!("{subject}\n{operation}\n{actor}").as_bytes());
    if expected != actual {
        return Err(CoreError::new("NF-IADE-007").with_message("payload_digest 不匹配"));
    }
    let signature = b64_decode(receipt.get("signature").and_then(|v| v.as_str()).unwrap_or(""))?;
    let sig = ed25519_compact::Signature::from_slice(&signature)
        .map_err(|_| CoreError::new("NF-IADE-007").with_message("签名长度非法"))?;
    let public = receipt_verify_public_key(&home, &receipt)?;
    if let Some(pinned) = req.get("key_fingerprint").and_then(|v| v.as_str()).filter(|s| !s.is_empty()) {
        if pinned != sha256_hex(public.as_ref()) {
            return Err(CoreError::new("NF-IADE-007").with_message("回执签名钥匙不是调用方钉住的 key_fingerprint"));
        }
    }
    public
        .verify(receipt_signing_text(&receipt).as_bytes(), &sig)
        .map_err(|_| CoreError::new("NF-IADE-007").with_message("签名不匹配"))?;
    Ok((0, json!({"verified": true, "id": receipt["id"]})))
}

fn csv_escape(s: &str) -> String {
    if s.contains(',') || s.contains('"') || s.contains('\n') || s.contains('\r') {
        format!("\"{}\"", s.replace('"', "\"\""))
    } else {
        s.to_string()
    }
}

pub fn iade_export_annotations(req: &Value) -> OpOutcome {
    let home = home_of(req)?;
    let out_path = req_str(req, "out_path")?;
    let doc_filter = opt_str(req, "document_id")?;
    let at = now(req);
    let ws = load_workspace(&home, &at)?;
    let reviews = load_reviews(&home);
    let rows: Vec<Value> = ws["annotations"]
        .as_array()
        .map(|arr| {
            arr.iter()
                .filter(|a| doc_filter.map(|d| a["document_id"].as_str() == Some(d)).unwrap_or(true))
                .cloned()
                .collect()
        })
        .unwrap_or_default();
    if rows.is_empty() {
        return Err(CoreError::new("NF-IADE-003").with_message("没有可导出的标注"));
    }
    let mut csv = String::from("id,document_id,block_id,kind,text,created_at,review_status
");
    for a in &rows {
        let id = a["id"].as_str().unwrap_or("");
        csv.push_str(&format!(
            "{},{},{},{},{},{},{}\n",
            csv_escape(a["id"].as_str().unwrap_or("")),
            csv_escape(a["document_id"].as_str().unwrap_or("")),
            csv_escape(a["block_id"].as_str().unwrap_or("")),
            csv_escape(a["kind"].as_str().unwrap_or("")),
            csv_escape(a["text"].as_str().unwrap_or("")),
            csv_escape(a["created_at"].as_str().unwrap_or("")),
            csv_escape(&review_status(&reviews, id))
        ));
    }
    let out = PathBuf::from(out_path);
    crate::fsutil::write_bytes(&out, csv.as_bytes())?;
    Ok((0, json!({"path": out.to_string_lossy(), "annotations": rows.len(), "bytes": csv.len()})))
}

pub fn iade_import_folder(req: &Value) -> OpOutcome {
    let home = home_of(req)?;
    let dir = req_str(req, "dir")?;
    let at = now(req);
    let dir = PathBuf::from(dir);
    if !dir.is_dir() {
        return Err(CoreError::new("NF-IADE-005").with_message("目录不存在"));
    }
    let recursive = opt_bool(req, "recursive")?;
    const MAX_FILES: usize = 1000;
    const MAX_DEPTH: usize = 8;
    fn collect_files(
        dir: &Path,
        recursive: bool,
        depth: usize,
        out: &mut Vec<PathBuf>,
        skipped: &mut usize,
    ) -> Result<(), CoreError> {
        if depth > MAX_DEPTH || out.len() >= MAX_FILES {
            *skipped += 1;
            return Ok(());
        }
        let mut entries: Vec<_> = fs::read_dir(dir)
            .map_err(io_err)?
            .filter_map(|e| e.ok())
            .collect();
        entries.sort_by_key(|e| e.file_name());
        for entry in entries {
            if out.len() >= MAX_FILES {
                *skipped += 1;
                break;
            }
            let path = entry.path();
            if path.is_dir() {
                if recursive {
                    collect_files(&path, true, depth + 1, out, skipped)?;
                } else {
                    *skipped += 1;
                }
            } else if path.is_file() {
                out.push(path);
            }
        }
        Ok(())
    }
    let mut paths = Vec::new();
    let mut skipped = 0usize;
    collect_files(&dir, recursive, 0, &mut paths, &mut skipped)?;
    let mut imported = 0usize;
    let mut errors = Vec::new();
    for path in paths {
        if !path.is_file() {
            skipped += 1;
            continue;
        }
        let ext = path.extension().and_then(|e| e.to_str()).unwrap_or("").to_lowercase();
        if !["md", "markdown", "txt", "json", "yaml", "yml", "csv", "html", "htm", "docx", "epub", "pdf"].contains(&ext.as_str()) {
            skipped += 1;
            continue;
        }
        let mut sub = Map::new();
        sub.insert("home".into(), Value::String(home.to_string_lossy().to_string()));
        sub.insert("path".into(), Value::String(path.to_string_lossy().to_string()));
        sub.insert("created_at".into(), Value::String(at.clone()));
        match iade_import_file(&Value::Object(sub)) {
            Ok((_, _)) => imported += 1,
            Err(e) => errors.push(json!({"path": path.file_name().and_then(|n| n.to_str()).unwrap_or(""), "code": e.code, "message": e.message})),
        }
    }
    Ok((0, json!({"imported": imported, "skipped": skipped, "errors": errors})))
}

pub fn iade_asset_create(req: &Value) -> OpOutcome {
    let home = home_of(req)?;
    let doc_id = req_str(req, "document_id")?;
    let out_dir = req_str(req, "out_dir")?;
    let at = now(req);
    let ws = load_workspace(&home, &at)?;
    let doc = find_doc(&ws, doc_id)
        .ok_or_else(|| CoreError::new("NF-IADE-003").with_message("文档不存在"))?
        .clone();
    let source = find_source(&ws, doc["source_id"].as_str().unwrap_or(doc_id)).cloned();
    let all_blocks = load_blocks(&home, &doc)?;
    let wanted: Vec<String> = req
        .get("block_ids")
        .and_then(|v| v.as_array())
        .map(|a| a.iter().filter_map(|v| v.as_str().map(|s| s.to_string())).collect())
        .unwrap_or_default();
    let blocks: Vec<Value> = if wanted.is_empty() {
        all_blocks
    } else {
        all_blocks.into_iter().filter(|b| b["id"].as_str().map(|id| wanted.iter().any(|w| w == id)).unwrap_or(false)).collect()
    };
    if blocks.is_empty() {
        return Err(CoreError::new("NF-IADE-001").with_message("没有选中的块"));
    }
    let content = format!(
        "# {}\n\n{}",
        doc["name"].as_str().unwrap_or("asset"),
        blocks.iter().map(|b| b["text"].as_str().unwrap_or("")).collect::<Vec<_>>().join("\n\n")
    );
    let content_digest = sha256_hex(content.as_bytes());
    let id = format!("as_{}", &content_digest[..16]);
    let mut payload = json!({
        "schema": "nf-iade-asset/1",
        "id": id,
        "version": "0.1.0",
        "kind": req.get("kind").and_then(|v| v.as_str()).unwrap_or("report"),
        "title": doc["name"],
        "source_ids": [doc_id],
        "files": [{"path": "content.md", "digest": content_digest}],
        "license": source.as_ref().and_then(|s| s.get("license")).and_then(|v| v.as_str()).unwrap_or("unknown"),
        "license_status": source.as_ref().and_then(|s| s.get("license_status")).and_then(|v| v.as_str()).unwrap_or("needs-review"),
        "digest": content_digest
    });
    let kp = receipt_keypair(&home)?;
    let signing_bytes = crate::canonical::canonical_bytes(&payload)?;
    let sig = kp.sk.sign(&signing_bytes, None);
    payload["signature_alg"] = Value::String("Ed25519".into());
    payload["public_key"] = Value::String(b64_encode(&der_public(&kp.pk)));
    payload["signed_at"] = Value::String(at);
    payload["signature"] = Value::String(b64_encode(sig.as_ref()));
    if let Some(first) = validate("nf-iade-asset", &payload).first() {
        return Err(CoreError::new("NF-IADE-002")
            .with_message(format!("asset manifest 非法: {} @ {}", first.message, first.path)));
    }
    let dir = PathBuf::from(out_dir).join(&id);
    let canonical = home.join("iade").join("assets").join(&id);
    let manifest_bytes = serde_json::to_vec_pretty(&payload)
        .map_err(|e| CoreError::new("NF-IADE-002").with_message(e.to_string()))?;
    for target in [&canonical, &dir] {
        fs::create_dir_all(target).map_err(io_err)?;
        crate::fsutil::write_bytes(&target.join("content.md"), content.as_bytes())?;
        crate::fsutil::write_bytes(&target.join("manifest.json"), &manifest_bytes)?;
    }
    Ok((0, json!({"manifest": payload, "path": dir.join("manifest.json").to_string_lossy(), "canonical": canonical.join("manifest.json").to_string_lossy()})))
}

pub fn iade_asset_verify(req: &Value) -> OpOutcome {
    let _home = home_of(req)?;
    let manifest = verify_asset_manifest(req_str(req, "manifest_path")?)?;
    Ok((0, json!({"verified": true, "id": manifest["id"]})))
}

fn verify_asset_manifest(manifest_path: &str) -> Result<Value, CoreError> {
    let raw = fs::read(manifest_path).map_err(io_err)?;
    let manifest: Value = serde_json::from_slice(&raw)
        .map_err(|e| CoreError::new("NF-IADE-008").with_message(format!("manifest 非法: {e}")))?;
    if manifest.get("schema").and_then(|v| v.as_str()) != Some("nf-iade-asset/1") {
        return Err(CoreError::new("NF-IADE-008").with_message("asset schema 不符"));
    }
    if let Some(first) = validate("nf-iade-asset", &manifest).first() {
        return Err(CoreError::new("NF-IADE-008")
            .with_message(format!("asset manifest 非法: {}", first.message)));
    }
    let parent = Path::new(manifest_path).parent().unwrap_or(Path::new("."));
    if let Some(files) = manifest["files"].as_array() {
        for f in files {
            let path = f["path"].as_str().unwrap_or("");
            crate::fsutil::validate_rel_path(path).map_err(|_| {
                CoreError::new("NF-IADE-008").with_message(format!("asset 文件路径不安全：{path}"))
            })?;
            let digest = f["digest"].as_str().unwrap_or("");
            let bytes = fs::read(parent.join(path)).map_err(io_err)?;
            if sha256_hex(&bytes) != digest {
                return Err(CoreError::new("NF-IADE-008").with_message(format!("文件摘要不符：{path}")));
            }
        }
    }
    let mut payload = manifest.clone();
    let signature = payload.get("signature").and_then(|v| v.as_str()).unwrap_or("").to_string();
    let public = payload.get("public_key").and_then(|v| v.as_str()).unwrap_or("").to_string();
    for k in ["signature", "signature_alg", "public_key", "signed_at"] {
        if let Some(m) = payload.as_object_mut() { m.remove(k); }
    }
    let sig = b64_decode(&signature)?;
    let sig = ed25519_compact::Signature::from_slice(&sig)
        .map_err(|_| CoreError::new("NF-IADE-008").with_message("签名长度非法"))?;
    let pk_der = b64_decode(&public)?;
    if pk_der.len() < 32 {
        return Err(CoreError::new("NF-IADE-008").with_message("公钥非法"));
    }
    let pk = ed25519_compact::PublicKey::from_slice(&pk_der[pk_der.len() - 32..])
        .map_err(|_| CoreError::new("NF-IADE-008").with_message("公钥非法"))?;
    let bytes = crate::canonical::canonical_bytes(&payload)?;
    pk.verify(&bytes, &sig)
        .map_err(|_| CoreError::new("NF-IADE-008").with_message("签名不匹配"))?;
    Ok(manifest)
}

pub fn iade_ccos_task(req: &Value) -> OpOutcome {
    let home = home_of(req)?;
    let doc_id = req_str(req, "document_id")?;
    let out_dir = req_str(req, "out_dir")?;
    let at = now(req);
    let ws = load_workspace(&home, &at)?;
    let doc = find_doc(&ws, doc_id)
        .ok_or_else(|| CoreError::new("NF-IADE-003").with_message("文档不存在"))?
        .clone();
    let source = find_source(&ws, doc["source_id"].as_str().unwrap_or(doc_id)).cloned();
    let all_blocks = load_blocks(&home, &doc)?;
    let wanted: Vec<String> = req
        .get("block_ids")
        .and_then(|v| v.as_array())
        .map(|a| a.iter().filter_map(|v| v.as_str().map(|s| s.to_string())).collect())
        .unwrap_or_default();
    let blocks: Vec<Value> = if wanted.is_empty() {
        all_blocks
    } else {
        all_blocks.into_iter().filter(|b| b["id"].as_str().map(|id| wanted.iter().any(|w| w == id)).unwrap_or(false)).collect()
    };
    if blocks.is_empty() {
        return Err(CoreError::new("NF-IADE-001").with_message("没有选中的块"));
    }
    let selected: Vec<&str> = blocks.iter().filter_map(|b| b["id"].as_str()).collect();
    let evidence = ws["annotations"]
        .as_array()
        .map(|a| a.iter().filter(|x| x["document_id"].as_str() == Some(doc_id) && x["block_id"].as_str().map(|b| selected.contains(&b)).unwrap_or(false)).count())
        .unwrap_or(0);
    let id = format!("ct_{}", &sha256_hex(format!("{doc_id}\n{}\n{at}", selected.join(",")).as_bytes())[..16]);
    let mut task = json!({
        "schema": "nf-iade-ccos-task/1",
        "id": id,
        "created_at": at,
        "source_ids": [doc_id],
        "block_ids": selected,
        "constraints": {
            "license_status": source.as_ref().and_then(|s| s.get("license_status")).and_then(|v| v.as_str()).unwrap_or("needs-review"),
            "selected_blocks": blocks.len(),
            "evidence_annotations": evidence
        },
        "instructions": "对选中块做证据抽取/一致性检查；只返回候选，不自动发布。",
        "policy": {"keys": "ccos-only", "auto_publish": false}
    });
    let digest = sha256_hex(&crate::canonical::canonical_bytes(&task)?);
    task["task_digest"] = Value::String(digest);
    if let Some(first) = validate("nf-iade-ccos-task", &task).first() {
        return Err(CoreError::new("NF-IADE-002")
            .with_message(format!("ccos task 非法: {} @ {}", first.message, first.path)));
    }
    let task_dir = home.join("iade").join("ccos").join("tasks");
    fs::create_dir_all(&task_dir).map_err(io_err)?;
    let bytes = serde_json::to_vec_pretty(&task)
        .map_err(|e| CoreError::new("NF-IADE-002").with_message(e.to_string()))?;
    let cache = task_dir.join(format!("{}.json", task["id"].as_str().unwrap_or("task")));
    crate::fsutil::write_bytes(&cache, &bytes)?;
    let out = PathBuf::from(out_dir).join("iade-ccos-task.json");
    crate::fsutil::write_bytes(&out, &bytes)?;
    Ok((0, json!({"task": task, "path": out.to_string_lossy(), "cache": cache.to_string_lossy()})))
}

pub fn iade_ccos_import_result(req: &Value) -> OpOutcome {
    let home = home_of(req)?;
    let path = req_str(req, "path")?;
    let at = now(req);
    let raw = fs::read(path).map_err(io_err)?;
    let result: Value = serde_json::from_slice(&raw)
        .map_err(|e| CoreError::new("NF-IADE-002").with_message(format!("CCOS result 非法: {e}")))?;
    if let Some(first) = validate("nf-iade-ccos-result", &result).first() {
        return Err(CoreError::new("NF-IADE-002")
            .with_message(format!("CCOS result schema 不符: {} @ {}", first.message, first.path)));
    }
    if result.get("human_review").and_then(|v| v.as_bool()) != Some(false) {
        return Err(CoreError::new("NF-IADE-001").with_message("human_review 必须为 false；由 IADE 内人审"));
    }
    let doc_id = result["document_id"].as_str().unwrap_or("");
    let task_id = result["task_id"].as_str().unwrap_or("");
    let mut ws = load_workspace(&home, &at)?;
    let doc = find_doc(&ws, doc_id)
        .ok_or_else(|| CoreError::new("NF-IADE-003").with_message("结果对应文档不存在"))?
        .clone();
    let blocks = load_blocks(&home, &doc)?;
    let task_path = home.join("iade").join("ccos").join("tasks").join(format!("{task_id}.json"));
    if task_path.is_file() {
        let task: Value = serde_json::from_slice(&fs::read(&task_path).map_err(io_err)?)
            .map_err(|e| CoreError::new("NF-IADE-002").with_message(e.to_string()))?;
        let expected = task["task_digest"].as_str().unwrap_or("");
        let actual = result["task_digest"].as_str().unwrap_or("");
        if !expected.is_empty() && expected != actual {
            return Err(CoreError::new("NF-IADE-001").with_message("result.task_digest 与本地 task 不符"));
        }
    }
    let candidates = result["candidates"].as_array().cloned().unwrap_or_default();
    let mut imported = 0usize;
    let mut conflicts = Vec::new();
    for c in &candidates {
        let block_id = c["block_id"].as_str().unwrap_or("");
        let text = c["text"].as_str().unwrap_or("");
        let kind = c["kind"].as_str().unwrap_or("evidence");
        if !blocks.iter().any(|b| b["id"].as_str() == Some(block_id)) {
            conflicts.push(json!({"block_id": block_id, "reason": "块不存在"}));
            continue;
        }
        let id = format!("a_{}", &sha256_hex(format!("{doc_id}\0{block_id}\0{text}\0{at}").as_bytes())[..12]);
        if ws["annotations"].as_array().map(|a| a.iter().any(|x| x["id"].as_str() == Some(&id))).unwrap_or(false) {
            continue;
        }
        array_mut(&mut ws, "annotations").push(json!({
            "id": id,
            "document_id": doc_id,
            "block_id": block_id,
            "kind": kind,
            "text": text,
            "created_at": at
        }));
        imported += 1;
    }
    ws["updated_at"] = Value::String(at);
    save_workspace(&home, &ws)?;
    Ok((0, json!({
        "schema": "nf-iade-ccos-result-import/1",
        "imported": imported,
        "candidates": candidates.len(),
        "conflicts": conflicts
    })))
}

fn reviews_path(home: &Path) -> PathBuf {
    home.join("iade").join("reviews.json")
}

fn load_reviews(home: &Path) -> Value {
    let path = reviews_path(home);
    if !path.is_file() {
        return json!({"annotations": {}});
    }
    fs::read_to_string(&path)
        .ok()
        .and_then(|s| serde_json::from_str::<Value>(&s).ok())
        .filter(|v| v.get("annotations").map(|a| a.is_object()).unwrap_or(false))
        .unwrap_or_else(|| json!({"annotations": {}}))
}

fn save_reviews(home: &Path, reviews: &Value) -> Result<(), CoreError> {
    let bytes = serde_json::to_vec_pretty(reviews)
        .map_err(|e| CoreError::new("NF-IADE-002").with_message(e.to_string()))?;
    atomic_write(&reviews_path(home), &bytes)
}

fn review_status(reviews: &Value, id: &str) -> String {
    reviews["annotations"][id]["status"]
        .as_str()
        .unwrap_or("candidate")
        .to_string()
}

fn with_review_status(mut annotation: Value, reviews: &Value) -> Value {
    let id = annotation["id"].as_str().unwrap_or("").to_string();
    annotation["review_status"] = Value::String(review_status(reviews, &id));
    annotation
}

pub fn iade_review_annotation(req: &Value) -> OpOutcome {
    let home = home_of(req)?;
    let id = req_str(req, "id")?;
    let decision = req_str(req, "decision")?;
    if decision != "accept" && decision != "reject" {
        return Err(CoreError::new("NF-IADE-001").with_message("decision 只能是 accept/reject"));
    }
    let at = now(req);
    let ws = load_workspace(&home, &at)?;
    let annotation = ws["annotations"]
        .as_array()
        .and_then(|a| a.iter().find(|x| x["id"].as_str() == Some(id)))
        .cloned()
        .ok_or_else(|| CoreError::new("NF-IADE-003").with_message("标注不存在"))?;
    let mut reviews = load_reviews(&home);
    reviews["annotations"][id] = json!({
        "status": if decision == "accept" { "accepted" } else { "rejected" },
        "reviewed_at": at
    });
    save_reviews(&home, &reviews)?;
    Ok((0, json!({"annotation": with_review_status(annotation, &reviews)})))
}

pub fn iade_catalog_export(req: &Value) -> OpOutcome {
    let home = home_of(req)?;
    let out_path = req_str(req, "out_path")?;
    let at = now(req);
    let assets_root = home.join("iade").join("assets");
    let mut assets = Vec::new();
    let mut skipped = 0usize;
    if assets_root.is_dir() {
        let mut dirs: Vec<_> = fs::read_dir(&assets_root)
            .map_err(io_err)?
            .filter_map(|e| e.ok())
            .filter(|e| e.path().is_dir())
            .collect();
        dirs.sort_by_key(|e| e.file_name());
        for dir in dirs {
            let manifest_path = dir.path().join("manifest.json");
            if !manifest_path.is_file() { continue; }
            let manifest: Value = match fs::read(&manifest_path)
                .ok()
                .and_then(|b| serde_json::from_slice(&b).ok())
            {
                Some(v) => v,
                None => continue,
            };
            if manifest.get("schema").and_then(|v| v.as_str()) != Some("nf-iade-asset/1") { continue; }
            if verify_asset_manifest(&manifest_path.to_string_lossy()).is_err() {
                skipped += 1;
                continue;
            }
            assets.push(json!({
                "id": manifest["id"],
                "digest": manifest["digest"],
                "license": manifest["license"],
                "title": manifest["title"]
            }));
        }
    }
    let mut catalog = json!({
        "schema": "nf-iade-catalog/1",
        "generated_at": at,
        "assets": assets,
        "license_status": "needs-review"
    });
    let kp = receipt_keypair(&home)?;
    let signing = crate::canonical::canonical_bytes(&catalog)?;
    let sig = kp.sk.sign(&signing, None);
    catalog["signature"] = Value::String(b64_encode(sig.as_ref()));
    catalog["public_key"] = Value::String(b64_encode(&der_public(&kp.pk)));
    catalog["fingerprint"] = Value::String(sha256_hex(&*kp.pk));
    if let Some(first) = validate("nf-iade-catalog", &catalog).first() {
        return Err(CoreError::new("NF-IADE-002")
            .with_message(format!("catalog 非法: {}", first.message)));
    }
    let out = PathBuf::from(out_path);
    let bytes = serde_json::to_vec_pretty(&catalog)
        .map_err(|e| CoreError::new("NF-IADE-002").with_message(e.to_string()))?;
    crate::fsutil::write_bytes(&out, &bytes)?;
    Ok((0, json!({"path": out.to_string_lossy(), "assets": catalog["assets"].as_array().map(|a| a.len()).unwrap_or(0), "skipped": skipped, "bytes": bytes.len()})))
}

pub fn iade_catalog_verify(req: &Value) -> OpOutcome {
    let _home = home_of(req)?;
    let catalog_path = req_str(req, "catalog_path")?;
    let raw = fs::read(catalog_path).map_err(io_err)?;
    let catalog: Value = serde_json::from_slice(&raw)
        .map_err(|e| CoreError::new("NF-IADE-009").with_message(format!("catalog 非法: {e}")))?;
    if catalog.get("schema").and_then(|v| v.as_str()) != Some("nf-iade-catalog/1") {
        return Err(CoreError::new("NF-IADE-009").with_message("catalog schema 不符"));
    }
    if let Some(first) = validate("nf-iade-catalog", &catalog).first() {
        return Err(CoreError::new("NF-IADE-009")
            .with_message(format!("catalog 非法: {}", first.message)));
    }
    let signature = catalog["signature"].as_str().unwrap_or("").to_string();
    let public = catalog["public_key"].as_str().unwrap_or("").to_string();
    let fingerprint = catalog["fingerprint"].as_str().unwrap_or("").to_string();
    let mut payload = catalog.clone();
    for k in ["signature", "public_key", "fingerprint"] {
        if let Some(m) = payload.as_object_mut() { m.remove(k); }
    }
    let sig = b64_decode(&signature)?;
    let sig = ed25519_compact::Signature::from_slice(&sig)
        .map_err(|_| CoreError::new("NF-IADE-009").with_message("签名长度非法"))?;
    let pk_der = b64_decode(&public)?;
    if pk_der.len() < 32 {
        return Err(CoreError::new("NF-IADE-009").with_message("公钥非法"));
    }
    let pk = ed25519_compact::PublicKey::from_slice(&pk_der[pk_der.len() - 32..])
        .map_err(|_| CoreError::new("NF-IADE-009").with_message("公钥非法"))?;
    if fingerprint != sha256_hex(&*pk) {
        return Err(CoreError::new("NF-IADE-009").with_message("公钥指纹不匹配"));
    }
    let bytes = crate::canonical::canonical_bytes(&payload)?;
    pk.verify(&bytes, &sig)
        .map_err(|_| CoreError::new("NF-IADE-009").with_message("目录签名不匹配"))?;
    Ok((0, json!({
        "verified": true,
        "assets": catalog["assets"].as_array().map(|a| a.len()).unwrap_or(0)
    })))
}

pub fn iade_delete_document(req: &Value) -> OpOutcome {
    let home = home_of(req)?;
    let doc_id = req_str(req, "document_id")?;
    let at = now(req);
    let mut ws = load_workspace(&home, &at)?;
    let doc = find_doc(&ws, doc_id)
        .ok_or_else(|| CoreError::new("NF-IADE-003").with_message("文档不存在"))?
        .clone();
    let text_digest = doc["text_digest"].as_str().unwrap_or("").to_string();
    let removed_annotations: Vec<String> = ws["annotations"]
        .as_array()
        .map(|a| a.iter().filter(|x| x["document_id"].as_str() == Some(doc_id)).filter_map(|x| x["id"].as_str().map(|s| s.to_string())).collect())
        .unwrap_or_default();
    array_mut(&mut ws, "documents").retain(|d| d["id"].as_str() != Some(doc_id));
    array_mut(&mut ws, "sources").retain(|s| s["id"].as_str() != Some(doc_id));
    array_mut(&mut ws, "annotations").retain(|a| a["document_id"].as_str() != Some(doc_id));
    let mut reviews = load_reviews(&home);
    if let Some(map) = reviews["annotations"].as_object_mut() {
        for id in &removed_annotations {
            map.remove(id);
        }
    }
    save_reviews(&home, &reviews)?;
    ws["updated_at"] = Value::String(at);
    save_workspace(&home, &ws)?;
    let blocks = blocks_path(&home, doc_id);
    if blocks.is_file() {
        fs::remove_file(&blocks).map_err(io_err)?;
    }
    let still_used = ws["documents"]
        .as_array()
        .map(|d| d.iter().any(|x| x["text_digest"].as_str() == Some(&text_digest)))
        .unwrap_or(false);
    if !still_used && !text_digest.is_empty() {
        let object = object_path(&home, &text_digest);
        if object.is_file() {
            fs::remove_file(&object).map_err(io_err)?;
        }
    }
    Ok((0, json!({"deleted": doc_id, "annotations": removed_annotations.len()})))
}

pub fn iade_repair(req: &Value) -> OpOutcome {
    let home = home_of(req)?;
    let at = now(req);
    let ws = load_workspace(&home, &at)?;
    let mut rebuilt = 0usize;
    let mut missing_objects = Vec::new();
    let mut orphan_annotations = Vec::new();
    let docs = ws["documents"].as_array().cloned().unwrap_or_default();
    for doc in &docs {
        let id = doc["id"].as_str().unwrap_or("");
        let digest = doc["text_digest"].as_str().unwrap_or("");
        if !object_path(&home, digest).is_file() {
            missing_objects.push(id.to_string());
            continue;
        }
        if !blocks_path(&home, id).is_file() {
            let text = text_of(&home, doc)?;
            let blocks = blocks_from_text(id, &text);
            save_blocks(&home, id, &blocks)?;
            rebuilt += 1;
        }
    }
    for annotation in ws["annotations"].as_array().cloned().unwrap_or_default() {
        let doc_id = annotation["document_id"].as_str().unwrap_or("");
        let block_id = annotation["block_id"].as_str().unwrap_or("");
        let doc = docs.iter().find(|d| d["id"].as_str() == Some(doc_id));
        let exists = match doc {
            Some(d) => load_blocks(&home, d).map(|bs| bs.iter().any(|b| b["id"].as_str() == Some(block_id))).unwrap_or(false),
            None => false,
        };
        if !exists {
            orphan_annotations.push(annotation["id"].as_str().unwrap_or("").to_string());
        }
    }
    Ok((0, json!({
        "documents": docs.len(),
        "rebuilt_blocks": rebuilt,
        "missing_objects": missing_objects,
        "orphan_annotations": orphan_annotations
    })))
}

pub fn iade_stats(req: &Value) -> OpOutcome {
    let home = home_of(req)?;
    let at = now(req);
    let ws = load_workspace(&home, &at)?;
    let docs = ws["documents"].as_array().cloned().unwrap_or_default();
    let mut blocks = 0usize;
    for doc in &docs {
        blocks += load_blocks(&home, doc)?.len();
    }
    let annotations = ws["annotations"].as_array().cloned().unwrap_or_default();
    let reviews = load_reviews(&home);
    let mut candidates = 0usize;
    let mut accepted = 0usize;
    let mut rejected = 0usize;
    for a in &annotations {
        match review_status(&reviews, a["id"].as_str().unwrap_or("")).as_str() {
            "accepted" => accepted += 1,
            "rejected" => rejected += 1,
            _ => candidates += 1,
        }
    }
    let assets = if home.join("iade").join("assets").is_dir() {
        fs::read_dir(home.join("iade").join("assets"))
            .map_err(io_err)?
            .filter_map(|e| e.ok())
            .filter(|e| e.path().is_dir())
            .count()
    } else { 0 };
    let receipts = if home.join("iade").join("receipts").is_dir() {
        fs::read_dir(home.join("iade").join("receipts"))
            .map_err(io_err)?
            .filter_map(|e| e.ok())
            .filter(|e| e.path().is_file())
            .count()
    } else { 0 };
    Ok((0, json!({
        "documents": docs.len(),
        "blocks": blocks,
        "annotations": annotations.len(),
        "candidates": candidates,
        "accepted": accepted,
        "rejected": rejected,
        "assets": assets,
        "receipts": receipts
    })))
}

#[cfg(test)]
mod pdf_tests {
    use super::*;

    #[test]
    fn cmap_maps_cid_to_unicode() {
        let cmap_text = r#"
/CIDInit /ProcSet findresource begin
begincmap
1 begincodespacerange
<0000><FFFF>
endcodespacerange
2 beginbfrange
<20bc><20bc><4e2d>
<25ca><25ca><533b>
endbfrange
1 beginbfchar
<0003><0020>
endbfchar
endcmap
"#;
        let mut map = HashMap::new();
        pdf_parse_cmap(cmap_text, &mut map);
        assert_eq!(pdf_decode_bytes(&[0x20, 0xbc], &map), "中");
        assert_eq!(pdf_decode_bytes(&[0x25, 0xca], &map), "医");
        assert_eq!(pdf_decode_bytes(&[0x00, 0x03], &map), " ");
    }

    #[test]
    fn ascii85_decodes_pdf_filter() {
        let decoded = pdf_ascii85(b"87cURD]i,\"Ebo80~>").expect("ascii85");
        assert_eq!(decoded, b"Hello World!");
    }
}
