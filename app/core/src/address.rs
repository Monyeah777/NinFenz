//! V6-07 对象地址（稳定链接）：nf://{kind}/{id}[@{pin}][/{subkind}/{subid}]
//!
//! 语法（canonical）：小写 scheme + 合法 kind；id 段 RFC3986 percent-encoding；
//! 无尾斜线、无 query/fragment；pin 按 kind 固定（order→revision、module→version、
//! asset/document→digest）。解析是只读的：给定 store 快照返回 nf-address-result/1。
//! alias 只增不删；n 旧地址 moved + successor。pin 不匹配绝不回退到 head。

use crate::canonical::digest_value;
use crate::error::{CoreError, OpOutcome};
use crate::schema::validate;
use serde_json::{json, Value};
use std::collections::BTreeSet;

pub const ADDRESS_SCHEMA: &str = "nf-object-address";
pub const RESULT_SCHEMA: &str = "nf-address-result";
pub const ALIAS_SCHEMA: &str = "nf-address-alias";

const TOP_KINDS: [&str; 4] = ["order", "document", "module", "asset"];
const MAX_ADDRESS_LEN: usize = 2048;
const MAX_ID_CHARS: usize = 256;
const MAX_ALIAS_HOPS: usize = 16;

#[derive(Clone, Debug)]
pub struct Parsed {
    pub uri: String,
    pub kind: String,
    pub id: String,
    pub pin_kind: Option<String>,
    pub pin_value: Option<String>,
    pub subpath: Vec<(String, String)>,
}

fn is_unreserved(b: u8) -> bool {
    b.is_ascii_alphanumeric() || matches!(b, b'-' | b'.' | b'_' | b'~')
}

pub fn pct_encode(s: &str) -> String {
    let mut out = String::new();
    for &b in s.as_bytes() {
        if is_unreserved(b) {
            out.push(b as char);
        } else {
            out.push_str(&format!("%{:02X}", b));
        }
    }
    out
}

fn hexval(b: u8) -> Option<u8> {
    match b {
        b'0'..=b'9' => Some(b - b'0'),
        b'a'..=b'f' => Some(b - b'a' + 10),
        b'A'..=b'F' => Some(b - b'A' + 10),
        _ => None,
    }
}

pub fn pct_decode(s: &str) -> Result<String, String> {
    let bytes = s.as_bytes();
    let mut out: Vec<u8> = Vec::with_capacity(bytes.len());
    let mut i = 0usize;
    while i < bytes.len() {
        if bytes[i] == b'%' {
            if i + 2 >= bytes.len() {
                return Err("percent-encoding 不完整（% 后需两位 hex）".to_string());
            }
            let hi = hexval(bytes[i + 1]).ok_or_else(|| "percent-encoding 非法 hex".to_string())?;
            let lo = hexval(bytes[i + 2]).ok_or_else(|| "percent-encoding 非法 hex".to_string())?;
            out.push(hi * 16 + lo);
            i += 3;
        } else {
            out.push(bytes[i]);
            i += 1;
        }
    }
    String::from_utf8(out).map_err(|_| "percent-encoding 解出的不是合法 UTF-8".to_string())
}

fn addr_err(msg: impl Into<String>) -> CoreError {
    CoreError::new("NF-ADDR-001").with_message(msg.into())
}

fn validate_id(decoded: &str, what: &str) -> Result<(), String> {
    if decoded.is_empty() {
        return Err(format!("{what} 不能为空"));
    }
    if decoded == "." || decoded == ".." {
        return Err(format!("{what} 不允许 . 或 ..（路径逃逸）"));
    }
    if decoded.starts_with('/') {
        return Err(format!("{what} 不允许绝对路径（以 / 开头）"));
    }
    if decoded.contains('\\') {
        return Err(format!("{what} 不允许反斜杠（UNC/路径逃逸）"));
    }
    if decoded.len() >= 2
        && decoded.as_bytes()[0].is_ascii_alphabetic()
        && decoded.as_bytes()[1] == b':'
    {
        return Err(format!("{what} 不允许盘符（如 C:）"));
    }
    if decoded.chars().any(|c| (c as u32) < 0x20 || c == '\u{7f}') {
        return Err(format!("{what} 含控制字符"));
    }
    if decoded.chars().count() > MAX_ID_CHARS {
        return Err(format!("{what} 超长（>{MAX_ID_CHARS} 字符）"));
    }
    for seg in decoded.split('/') {
        if seg == "." || seg == ".." {
            return Err(format!("{what} 含 . / .. 段（路径逃逸）"));
        }
    }
    Ok(())
}

/// 解析并规范化一个 nf:// 地址。失败返回 Err(CoreError NF-ADDR-001)。
pub fn parse_address(raw: &str) -> Result<Parsed, CoreError> {
    let bad = |m: String| addr_err(format!("地址不合法：{m}")).at("$");
    if raw.is_empty() {
        return Err(bad("空地址".to_string()));
    }
    if raw.len() > MAX_ADDRESS_LEN {
        return Err(bad(format!("地址超长（{} > {MAX_ADDRESS_LEN} 字节）", raw.len())));
    }
    if raw.as_bytes().len() < 5 || !raw.as_bytes()[..5].eq_ignore_ascii_case(b"nf://") {
        return Err(bad("scheme 必须是 nf://".to_string()));
    }
    let rest = &raw[5..];
    if rest.contains('?') || rest.contains('#') {
        return Err(bad("不允许 query/fragment（本地地址不借 HTTP 语义）".to_string()));
    }
    if rest.ends_with('/') {
        return Err(bad("不允许尾斜线".to_string()));
    }
    let parts: Vec<&str> = rest.split('/').collect();
    if parts.len() < 2 || parts.len() % 2 != 0 {
        return Err(bad("需要 kind/id（可再跟成对的 subkind/subid）".to_string()));
    }
    if parts.iter().any(|p| p.is_empty()) {
        return Err(bad("不允许空路径段/多余斜线".to_string()));
    }
    let kind = parts[0].to_ascii_lowercase();
    if !TOP_KINDS.contains(&kind.as_str()) {
        return Err(bad(format!(
            "顶层 kind 必须是 {} 之一（block/slot/run 须作为子路径）",
            TOP_KINDS.join("/")
        )));
    }

    // --- id 段（可带 @pin）
    let id_seg = parts[1];
    let (id_raw, pin_raw) = match id_seg.split_once('@') {
        Some((a, b)) => {
            if b.contains('@') || b.is_empty() || a.is_empty() {
                return Err(bad("id@pin 语法非法".to_string()));
            }
            (a, Some(b))
        }
        None => (id_seg, None),
    };
    let id = pct_decode(id_raw).map_err(|e| bad(format!("id 段 {e}")))?;
    validate_id(&id, "id 段").map_err(|e| bad(e))?;

    let (pin_kind, pin_value) = match pin_raw {
        None => (None, None),
        Some(p) => {
            let v = pct_decode(p).map_err(|e| bad(format!("pin 段 {e}")))?;
            match kind.as_str() {
                "order" => {
                    if v.is_empty() || !v.bytes().all(|b| b.is_ascii_digit()) {
                        return Err(bad("order 的 pin 必须是正整数的 revision".to_string()));
                    }
                    let n: u64 = v.parse().map_err(|_| bad("revision 必须是正整数".to_string()))?;
                    if n < 1 {
                        return Err(bad("revision 必须 >= 1".to_string()));
                    }
                    (Some("revision".to_string()), Some(n.to_string()))
                }
                "module" => {
                    if v.is_empty() {
                        return Err(bad("module 的 pin(version) 不能为空".to_string()));
                    }
                    (Some("version".to_string()), Some(v))
                }
                "asset" | "document" => {
                    if v.len() != 64 || !v.bytes().all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase()) {
                        return Err(bad("digest pin 必须是 64 位小写 hex".to_string()));
                    }
                    (Some("digest".to_string()), Some(v))
                }
                _ => return Err(bad("该 kind 不支持 pin".to_string())),
            }
        }
    };

    // --- subpath 对（允许的 kind 因父 kind 而异）
    let mut subpath: Vec<(String, String)> = Vec::new();
    let mut i = 2usize;
    while i < parts.len() {
        let sk = parts[i].to_ascii_lowercase();
        let sid = pct_decode(parts[i + 1]).map_err(|e| bad(format!("subpath id {e}")))?;
        validate_id(&sid, "subpath id").map_err(|e| bad(e))?;
        let ok = match kind.as_str() {
            "order" => sk == "slot" || sk == "run",
            "document" => sk == "block",
            _ => false,
        };
        if !ok {
            return Err(bad(format!("kind={kind} 不允许子路径 {sk}")));
        }
        if subpath.iter().any(|(a, _)| a == &sk) {
            return Err(bad(format!("子路径 {sk} 重复")));
        }
        subpath.push((sk, sid));
        i += 2;
    }

    let mut uri = format!("nf://{}/{}", kind, pct_encode(&id));
    if let (Some(_), Some(v)) = (&pin_kind, &pin_value) {
        uri.push('@');
        uri.push_str(&pct_encode(v));
    }
    for (sk, sid) in &subpath {
        uri.push('/');
        uri.push_str(sk);
        uri.push('/');
        uri.push_str(&pct_encode(sid));
    }
    Ok(Parsed {
        uri,
        kind,
        id,
        pin_kind,
        pin_value,
        subpath,
    })
}

fn pin_json(p: &Parsed) -> Value {
    match (&p.pin_kind, &p.pin_value) {
        (Some(k), Some(v)) => json!({"kind": k, "value": v}),
        _ => Value::Null,
    }
}

fn parsed_to_value(p: &Parsed) -> Value {
    let sub: Vec<Value> = p
        .subpath
        .iter()
        .map(|(k, i)| json!({"kind": k, "id": i}))
        .collect();
    json!({
        "schema": "nf-object-address/1",
        "uri": p.uri,
        "kind": p.kind,
        "id": p.id,
        "pin": pin_json(p),
        "subpath": sub,
    })
}

/// op address-parse：{address} → nf-object-address/1（合法）；非法 → NF-ADDR-001 (1)。
pub fn address_parse(req: &Value) -> OpOutcome {
    let raw = req
        .get("address")
        .and_then(Value::as_str)
        .ok_or_else(|| crate::ops::usage("address-parse 需要 address 字符串"))?;
    let p = parse_address(raw)?;
    let v = parsed_to_value(&p);
    let issues = validate(ADDRESS_SCHEMA, &v);
    if let Some(first) = issues.first() {
        return Err(CoreError::new("NF-ADDR-008")
            .with_message(format!("address 解析结果未过 schema：{}", first.message))
            .with_exit(3));
    }
    Ok((0, v))
}

// ============================================================ resolver

fn arr<'a>(store: &'a Value, key: &str) -> &'a [Value] {
    store
        .get(key)
        .and_then(Value::as_array)
        .map(|a| a.as_slice())
        .unwrap_or(&[])
}

fn sv<'a>(v: &'a Value, k: &str) -> &'a str {
    v.get(k).and_then(Value::as_str).unwrap_or("")
}

fn empty_result(raw: &str, state: &str, parsed: Option<&Parsed>, object: Value, successor: Value,
                message: &str, fix: &str, code: &str) -> Value {
    let (kind, id, pin) = match parsed {
        Some(p) => (json!(p.kind), json!(p.id), pin_json(p)),
        None => (Value::Null, Value::Null, Value::Null),
    };
    json!({
        "schema": "nf-address-result/1",
        "address": raw,
        "state": state,
        "kind": kind,
        "id": id,
        "pin": pin,
        "object": object,
        "successor": successor,
        "message": message,
        "fix": fix,
        "code": code,
    })
}

fn order_object(o: &Value) -> Value {
    let mut m = json!({
        "kind": "order",
        "id": sv(o, "id"),
        "revision": o.get("revision").cloned().unwrap_or(Value::Null),
        "canonical_digest": o.get("canonical_digest").cloned().unwrap_or(Value::Null),
    });
    if let Some(t) = o.get("title") {
        m["title"] = t.clone();
    }
    if let Some(st) = o.get("state") {
        m["state"] = st.clone();
    }
    m
}

fn find_alias<'a>(store: &'a Value, uri: &str) -> Option<&'a Value> {
    for a in arr(store, "aliases") {
        let f = sv(a, "from");
        let canon = parse_address(f).map(|p| p.uri).unwrap_or_else(|_| f.to_string());
        if canon == uri {
            return Some(a);
        }
    }
    None
}

fn forbidden(store: &Value, uri: &str) -> bool {
    arr(store, "forbidden").iter().any(|x| {
        let s = x.as_str().unwrap_or("");
        let c = parse_address(s).map(|p| p.uri).unwrap_or_else(|_| s.to_string());
        c == uri
    })
}

fn resolve_object(p: &Parsed, store: &Value) -> (String, Value, String, String, String) {
    // returns (state, object, message, fix, code)
    match p.kind.as_str() {
        "order" => resolve_order(p, store),
        "document" => resolve_document(p, store),
        "module" => resolve_module(p, store),
        "asset" => resolve_asset(p, store),
        _ => (
            "invalid".to_string(),
            Value::Null,
            format!("未知 kind：{}", p.kind),
            "地址形如 nf://order/<id> / nf://document/<id> / nf://module/<id>@<ver> / nf://asset/<id>".to_string(),
            "NF-ADDR-001".to_string(),
        ),
    }
}

fn rev_list(store: &Value, id: &str) -> Vec<String> {
    let mut out: BTreeSet<String> = BTreeSet::new();
    for o in arr(store, "orders").iter().chain(arr(store, "revisions").iter()) {
        if sv(o, "id") == id {
            if let Some(r) = o.get("revision").and_then(Value::as_u64) {
                out.insert(r.to_string());
            }
        }
    }
    out.into_iter().collect()
}

fn resolve_order(p: &Parsed, store: &Value) -> (String, Value, String, String, String) {
    let id = p.id.as_str();
    let orders = arr(store, "orders");
    let revisions = arr(store, "revisions");
    let current = orders.iter().find(|o| sv(o, "id") == id);
    let any = current.is_some() || revisions.iter().any(|o| sv(o, "id") == id);
    if !any {
        return (
            "missing".to_string(),
            Value::Null,
            format!("对象不存在：nf://order/{id}"),
            "确认 id 是否正确；用 nf order list 看已有生产单".to_string(),
            "NF-ADDR-002".to_string(),
        );
    }
    let want_rev: Option<u64> = if p.pin_kind.as_deref() == Some("revision") {
        p.pin_value.as_deref().and_then(|v| v.parse().ok())
    } else {
        None
    };
    let found: Option<&Value> = match want_rev {
        None => current,
        Some(r) => revisions
            .iter()
            .find(|o| sv(o, "id") == id && o.get("revision").and_then(Value::as_u64) == Some(r))
            .or_else(|| current.filter(|o| o.get("revision").and_then(Value::as_u64) == Some(r))),
    };
    let Some(o) = found else {
        let avail = rev_list(store, id);
        return (
            "invalid".to_string(),
            Value::Null,
            format!(
                "pin 的 revision {} 不存在（可用 revision：{}）；不回退到 head",
                want_rev.map(|x| x.to_string()).unwrap_or_default(),
                avail.join(",")
            ),
            "改 pin 为可用 revision，或去掉 pin 打开当前 head".to_string(),
            "NF-ADDR-003".to_string(),
        );
    };
    if want_rev.is_none() && sv(o, "state") == "archived" {
        return (
            "retired".to_string(),
            order_object(o),
            "该生产单已归档（archived）：地址仍指向同一对象，只读".to_string(),
            "如需继续编辑，revise 或新建生产单".to_string(),
            "NF-ADDR-006".to_string(),
        );
    }
    let rev = o.get("revision").cloned().unwrap_or(Value::Null);
    // subpath
    if let Some((sk, sid)) = p.subpath.first() {
        if sk == "slot" {
            let slots = o.get("slots").and_then(Value::as_array);
            match slots {
                None => {
                    return (
                        "missing".to_string(),
                        Value::Null,
                        "store 快照缺 slots 数据，无法验证 slot 子地址".to_string(),
                        "在 store.orders[] 里带 slots[]（order inputs 的 slot 名）".to_string(),
                        "NF-ADDR-002".to_string(),
                    );
                }
                Some(a) => {
                    if !a.iter().any(|x| x.as_str() == Some(sid.as_str())) {
                        return (
                            "missing".to_string(),
                            Value::Null,
                            format!("槽位 {sid} 不在 order {id} revision {rev} 的 slots 里"),
                            "用 order show 看该 revision 的 inputs[].slot".to_string(),
                            "NF-ADDR-002".to_string(),
                        );
                    }
                    let d = digest_value(&json!({"kind": "slot", "order_id": id, "revision": rev, "slot": sid}))
                        .unwrap_or_default();
                    let obj = json!({
                        "kind": "slot", "id": sid, "order_id": id, "revision": rev,
                        "canonical_digest": d,
                    });
                    return ("resolved".to_string(), obj, String::new(), String::new(), String::new());
                }
            }
        }
        if sk == "run" {
            let runs = arr(store, "runs");
            let hit = runs.iter().find(|r| {
                sv(r, "order_id") == id
                    && r.get("revision").and_then(Value::as_u64) == rev.as_u64()
                    && (sv(r, "run_key") == sid || sv(r, "run_dir").ends_with(&format!("/{sid}")))
            });
            return match hit {
                Some(r) => {
                    let d = digest_value(r).unwrap_or_default();
                    let mut obj = json!({
                        "kind": "run", "id": sid, "order_id": id, "revision": rev,
                        "run_id": r.get("run_id").cloned().unwrap_or(Value::Null),
                        "run_key": sv(r, "run_key"),
                        "canonical_digest": r.get("canonical_digest").cloned().unwrap_or(json!(d)),
                    });
                    if let Some(rd) = r.get("run_dir") {
                        obj["run_dir"] = rd.clone();
                    }
                    if let Some(pd) = r.get("plan_digest") {
                        obj["plan_digest"] = pd.clone();
                    }
                    ("resolved".to_string(), obj, String::new(), String::new(), String::new())
                }
                None => (
                    "missing".to_string(),
                    Value::Null,
                    format!("run {sid} 不在 order {id} revision {rev} 的 runs 里"),
                    "用 nf order show 看 runs[] 的 run_dir 尾段（run_key）".to_string(),
                    "NF-ADDR-002".to_string(),
                ),
            };
        }
    }
    ("resolved".to_string(), order_object(o), String::new(), String::new(), String::new())
}

fn resolve_document(p: &Parsed, store: &Value) -> (String, Value, String, String, String) {
    let docs = arr(store, "documents");
    let Some(d) = docs.iter().find(|d| sv(d, "id") == p.id) else {
        return (
            "missing".to_string(),
            Value::Null,
            format!("文档不存在：nf://document/{}", p.id),
            "确认 doc_id；文档改名不改 doc_id".to_string(),
            "NF-ADDR-002".to_string(),
        );
    };
    let digest = sv(d, "digest");
    if p.pin_kind.as_deref() == Some("digest") {
        if p.pin_value.as_deref() != Some(digest) {
            return (
                "invalid".to_string(),
                Value::Null,
                format!("pin digest 与文档当前 digest 不符（{digest}）；不回退"),
                "改用当前 digest 或去掉 pin".to_string(),
                "NF-ADDR-003".to_string(),
            );
        }
    }
    if let Some((sk, sid)) = p.subpath.first() {
        if sk == "block" {
            let blocks = d.get("blocks").and_then(Value::as_array);
            let Some(blocks) = blocks else {
                return (
                    "missing".to_string(),
                    Value::Null,
                    "store 快照缺 blocks 数据".to_string(),
                    "在 store.documents[].blocks 里带 block id".to_string(),
                    "NF-ADDR-002".to_string(),
                );
            };
            let Some(b) = blocks.iter().find(|b| sv(b, "id") == sid) else {
                return (
                    "missing".to_string(),
                    Value::Null,
                    format!("block {sid} 不在 document {} 里", p.id),
                    "用 document 的 blocks[] 查 block id".to_string(),
                    "NF-ADDR-002".to_string(),
                );
            };
            let bd = b
                .get("digest")
                .and_then(Value::as_str)
                .map(String::from)
                .or_else(|| digest_value(b).ok())
                .unwrap_or_default();
            let obj = json!({
                "kind": "block", "id": sid, "document": p.id, "canonical_digest": bd,
            });
            return ("resolved".to_string(), obj, String::new(), String::new(), String::new());
        }
    }
    let mut obj = json!({
        "kind": "document", "id": p.id, "canonical_digest": digest,
    });
    if let Some(t) = d.get("title") {
        obj["title"] = t.clone();
    }
    ("resolved".to_string(), obj, String::new(), String::new(), String::new())
}

fn resolve_module(p: &Parsed, store: &Value) -> (String, Value, String, String, String) {
    let mods = arr(store, "modules");
    let same: Vec<&Value> = mods.iter().filter(|m| sv(m, "id") == p.id).collect();
    if same.is_empty() {
        return (
            "missing".to_string(),
            Value::Null,
            format!("模块不存在：nf://module/{}", p.id),
            "确认模块 id".to_string(),
            "NF-ADDR-002".to_string(),
        );
    }
    if p.pin_kind.as_deref() == Some("version") {
        let want = p.pin_value.as_deref().unwrap_or("");
        match same.iter().find(|m| sv(m, "version") == want) {
            Some(m) => (
                "resolved".to_string(),
                json!({
                    "kind": "module", "id": p.id, "version": sv(m, "version"),
                    "canonical_digest": m.get("digest").cloned().unwrap_or(Value::Null),
                }),
                String::new(),
                String::new(),
                String::new(),
            ),
            None => {
                let avail: Vec<String> = same.iter().map(|m| sv(m, "version").to_string()).collect();
                (
                    "invalid".to_string(),
                    Value::Null,
                    format!("module version pin {want} 不存在；可用版本：{}", avail.join(",")),
                    "改 pin 为已装版本或去掉 pin".to_string(),
                    "NF-ADDR-003".to_string(),
                )
            }
        }
    } else {
        let pick = same
            .iter()
            .max_by(|a, b| sv(a, "version").cmp(sv(b, "version")))
            .unwrap();
        (
            "resolved".to_string(),
            json!({
                "kind": "module", "id": p.id, "version": sv(pick, "version"),
                "canonical_digest": pick.get("digest").cloned().unwrap_or(Value::Null),
            }),
            String::new(),
            String::new(),
            String::new(),
        )
    }
}

fn resolve_asset(p: &Parsed, store: &Value) -> (String, Value, String, String, String) {
    let assets = arr(store, "assets");
    // 主键是 id；若 id 未命中且形如 digest，则按 digest 反查（nf://asset/<sha256>）
    let mut hit = assets.iter().find(|a| sv(a, "id") == p.id);
    if hit.is_none() && p.id.len() == 64 && p.id.bytes().all(|b| b.is_ascii_hexdigit()) {
        hit = assets.iter().find(|a| sv(a, "digest") == p.id);
    }
    let Some(a) = hit else {
        return (
            "missing".to_string(),
            Value::Null,
            format!("资产不存在：nf://asset/{}", p.id),
            "确认 asset id 或其 sha256 digest".to_string(),
            "NF-ADDR-002".to_string(),
        );
    };
    if p.pin_kind.as_deref() == Some("digest") {
        if p.pin_value.as_deref() != Some(sv(a, "digest")) {
            return (
                "invalid".to_string(),
                Value::Null,
                "asset 的 pin digest 与资产 digest 不符；不回退".to_string(),
                "改用资产当前 digest 或去掉 pin".to_string(),
                "NF-ADDR-003".to_string(),
            );
        }
    }
    (
        "resolved".to_string(),
        json!({
            "kind": "asset", "id": sv(a, "id"),
            "canonical_digest": a.get("digest").cloned().unwrap_or(Value::Null),
        }),
        String::new(),
        String::new(),
        String::new(),
    )
}

/// 只读解析。永远返回 nf-address-result/1（非法地址也给 state=invalid 的结构化结果）。
pub fn resolve_address(raw: &str, store: &Value) -> Value {
    let parsed = match parse_address(raw) {
        Ok(p) => p,
        Err(e) => {
            return empty_result(
                raw,
                "invalid",
                None,
                Value::Null,
                Value::Null,
                &e.message,
                "地址形如 nf://order/po_xxx@1（id 段 RFC3986 percent-encoding；不要 query/fragment）",
                "NF-ADDR-001",
            );
        }
    };

    let canon = parsed.uri.clone();
    // alias 链（有界）；同一地址只走过一次，出现环 → invalid
    let mut cur = parsed.clone();
    let mut seen: BTreeSet<String> = BTreeSet::new();
    let mut successor: Value = Value::Null;
    let mut moved = false;
    for _ in 0..MAX_ALIAS_HOPS {
        if !seen.insert(cur.uri.clone()) {
            return empty_result(
                &canon,
                "invalid",
                Some(&parsed),
                Value::Null,
                Value::Null,
                "alias 成环：迁移链回到已访问地址",
                "修 address-aliases.json；alias 不允许环",
                "NF-ADDR-004",
            );
        }
        match find_alias(store, &cur.uri) {
            Some(a) => {
                let to = sv(a, "to");
                match parse_address(to) {
                    Ok(np) => {
                        successor = json!(np.uri);
                        moved = true;
                        cur = np;
                    }
                    Err(e) => {
                        return empty_result(
                            &canon,
                            "invalid",
                            Some(&parsed),
                            Value::Null,
                            Value::Null,
                            &format!("alias 目标地址不合法：{}", e.message),
                            "修 address-aliases.json 的 to",
                            "NF-ADDR-004",
                        );
                    }
                }
            }
            None => break,
        }
    }

    if forbidden(store, &cur.uri) {
        return empty_result(
            &canon,
            "forbidden",
            Some(&parsed),
            Value::Null,
            Value::Null,
            "无权访问该对象（forbidden）：地址不携带凭据，仍需 capability 授权",
            "申请对应 capability 授权后重试；不要重试绕过",
            "NF-ADDR-005",
        );
    }

    let (state, object, message, fix, code) = resolve_object(&cur, store);

    if moved {
        let msg = if state == "resolved" {
            format!("该地址已迁移到 {}", cur.uri)
        } else {
            format!("该地址已迁移到 {}，但目标当前不可解析：{}", cur.uri, message)
        };
        let succ = if successor.is_null() { json!(cur.uri) } else { successor };
        return empty_result(
            &canon,
            "moved",
            Some(&parsed),
            object,
            succ,
            &msg,
            "使用 successor（旧地址作为永久别名保留）",
            "NF-ADDR-007",
        );
    }

    empty_result(&canon, &state, Some(&parsed), object, successor, &message, &fix, &code)
}

pub fn address_resolve(req: &Value) -> OpOutcome {
    let raw = req
        .get("address")
        .and_then(Value::as_str)
        .ok_or_else(|| crate::ops::usage("address-resolve 需要 address 字符串"))?;
    let store = req.get("store").cloned().unwrap_or_else(|| json!({}));
    let out = resolve_address(raw, &store);
    let issues = validate(RESULT_SCHEMA, &out);
    if let Some(first) = issues.first() {
        return Err(CoreError::new("NF-ADDR-008")
            .with_message(format!("address-resolve 结果未过 schema：{}（path={}）", first.message, first.path))
            .with_exit(3));
    }
    Ok((0, out))
}

// ============================================================ alias add

/// op address-alias-add：{aliases, alias, store?} → {schema:nf-address-alias-table/1, count, aliases}
pub fn address_alias_add(req: &Value) -> OpOutcome {
    let mut aliases: Vec<Value> = req
        .get("aliases")
        .and_then(Value::as_array)
        .cloned()
        .unwrap_or_default();
    let alias = req
        .get("alias")
        .filter(|a| a.is_object())
        .ok_or_else(|| crate::ops::usage("address-alias-add 需要 alias 对象 {from,to,reason,at,by}"))?;
    let from_raw = sv(alias, "from");
    let to_raw = sv(alias, "to");
    let from = parse_address(from_raw)?;
    let to = parse_address(to_raw)?;
    if from.uri == to.uri {
        return Err(CoreError::new("NF-ADDR-004")
            .with_message("alias 的 from 与 to 相同（自引用）")
            .at("$.alias.to"));
    }
    if from.kind != to.kind {
        return Err(CoreError::new("NF-ADDR-004")
            .with_message(format!("alias 的 kind 不一致：{} -> {}", from.kind, to.kind))
            .at("$.alias.to"));
    }
    for a in &aliases {
        if let Ok(p) = parse_address(sv(a, "from")) {
            if p.uri == from.uri {
                return Err(CoreError::new("NF-ADDR-004")
                    .with_message(format!("alias 已存在且不可覆盖：{}", from.uri))
                    .at("$.alias.from"));
            }
        }
    }
    // cycle: follow to → existing from→to chain; 若回到 from → 拒绝
    let mut walk = to.uri.clone();
    for _ in 0..MAX_ALIAS_HOPS {
        if walk == from.uri {
            return Err(CoreError::new("NF-ADDR-004")
                .with_message("alias 会成环（to 经现有别名链回到 from）")
                .at("$.alias.to"));
        }
        let mut next: Option<String> = None;
        for a in &aliases {
            if let Ok(p) = parse_address(sv(a, "from")) {
                if p.uri == walk {
                    if let Ok(np) = parse_address(sv(a, "to")) {
                        next = Some(np.uri);
                    }
                    break;
                }
            }
        }
        match next {
            Some(n) => walk = n,
            None => break,
        }
    }
    // 目标必须可解析（提供 store 时）
    if let Some(store) = req.get("store").filter(|s| s.is_object()) {
        let r = resolve_address(&to.uri, store);
        let st = sv(&r, "state");
        if st != "resolved" && st != "moved" {
            return Err(CoreError::new("NF-ADDR-004")
                .with_message(format!("alias 目标不可解析（state={st}）；拒绝登记指向不存在对象的别名"))
                .at("$.alias.to"));
        }
    }
    let record = json!({
        "schema": "nf-address-alias/1",
        "from": from.uri,
        "to": to.uri,
        "reason": alias.get("reason").and_then(Value::as_str).unwrap_or("identity moved").to_string(),
        "at": alias.get("at").and_then(Value::as_str).unwrap_or("1970-01-01T00:00:00Z").to_string(),
        "by": alias.get("by").and_then(Value::as_str).unwrap_or("user").to_string(),
    });
    let issues = validate(ALIAS_SCHEMA, &record);
    if let Some(first) = issues.first() {
        return Err(CoreError::new("NF-ADDR-004")
            .with_message(format!("alias 记录不合法：{}（path={}）", first.message, first.path))
            .at(first.path.clone()));
    }
    aliases.push(record);
    Ok((
        0,
        json!({
            "schema": "nf-address-alias-table/1",
            "count": aliases.len(),
            "aliases": aliases,
        }),
    ))
}

// ============================================================ index (perf + copy surface)

/// 由 store 快照派生全部可寻址地址（排序去重）→ nf-address-index/1。
pub fn address_index(req: &Value) -> OpOutcome {
    let store = req.get("store").cloned().unwrap_or_else(|| json!({}));
    let mut set: BTreeSet<String> = BTreeSet::new();
    for o in arr(&store, "orders").iter().chain(arr(&store, "revisions").iter()) {
        let id = sv(o, "id");
        if id.is_empty() {
            continue;
        }
        set.insert(format!("nf://order/{}", pct_encode(id)));
        if let Some(r) = o.get("revision").and_then(Value::as_u64) {
            set.insert(format!("nf://order/{}@{}", pct_encode(id), r));
        }
        if let Some(slots) = o.get("slots").and_then(Value::as_array) {
            for s in slots.iter().filter_map(Value::as_str) {
                set.insert(format!(
                    "nf://order/{}@{}/slot/{}",
                    pct_encode(id),
                    o.get("revision").and_then(Value::as_u64).unwrap_or(0),
                    pct_encode(s)
                ));
            }
        }
    }
    for r in arr(&store, "runs") {
        let oid = sv(r, "order_id");
        let rev = r.get("revision").and_then(Value::as_u64).unwrap_or(0);
        let key = sv(r, "run_key");
        if !oid.is_empty() && !key.is_empty() {
            set.insert(format!("nf://order/{}@{}/run/{}", pct_encode(oid), rev, pct_encode(key)));
        }
    }
    for d in arr(&store, "documents") {
        let id = sv(d, "id");
        if id.is_empty() {
            continue;
        }
        set.insert(format!("nf://document/{}", pct_encode(id)));
        for b in d.get("blocks").and_then(Value::as_array).into_iter().flatten() {
            let bid = sv(b, "id");
            if !bid.is_empty() {
                set.insert(format!("nf://document/{}/block/{}", pct_encode(id), pct_encode(bid)));
            }
        }
    }
    for m in arr(&store, "modules") {
        if !sv(m, "id").is_empty() && !sv(m, "version").is_empty() {
            set.insert(format!(
                "nf://module/{}@{}",
                pct_encode(sv(m, "id")),
                pct_encode(sv(m, "version"))
            ));
        }
    }
    for a in arr(&store, "assets") {
        if !sv(a, "id").is_empty() {
            set.insert(format!("nf://asset/{}", pct_encode(sv(a, "id"))));
        }
    }
    let list: Vec<Value> = set.iter().map(|s| json!(s)).collect();
    let d = digest_value(&Value::Array(list.clone())).unwrap_or_default();
    Ok((
        0,
        json!({
            "schema": "nf-address-index/1",
            "count": list.len(),
            "digest": d,
            "addresses": list,
        }),
    ))
}

/// 供 provenance 等复用：造一个规范化 order 地址（不含 title/path）。
pub fn order_uri(id: &str, revision: Option<i64>) -> Option<String> {
    let raw = match revision {
        Some(r) if r >= 1 => format!("nf://order/{}@{}", pct_encode(id), r),
        _ => format!("nf://order/{}", pct_encode(id)),
    };
    parse_address(&raw).ok().map(|p| p.uri)
}

pub fn module_uri(id: &str, version: &str) -> Option<String> {
    let raw = if version.is_empty() {
        format!("nf://module/{}", pct_encode(id))
    } else {
        format!("nf://module/{}@{}", pct_encode(id), pct_encode(version))
    };
    parse_address(&raw).ok().map(|p| p.uri)
}

pub fn asset_uri(key: &str) -> Option<String> {
    parse_address(&format!("nf://asset/{}", pct_encode(key))).ok().map(|p| p.uri)
}

/// order 的 slot 子地址（供 provenance links 等复用）。
pub fn order_slot_uri(order_id: &str, revision: Option<i64>, slot: &str) -> Option<String> {
    let rev = revision.unwrap_or(0);
    if rev < 1 {
        return None;
    }
    let raw = format!(
        "nf://order/{}@{}/slot/{}",
        pct_encode(order_id),
        rev,
        pct_encode(slot)
    );
    parse_address(&raw).ok().map(|p| p.uri)
}