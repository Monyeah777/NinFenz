//! V6-07 S1/S3：nf-object-address/1 解析/规范化、地址 resolver 六态、alias、index。

#[path = "common/mod.rs"]
mod common;

use common::*;
use nf_app_core::address::{parse_address, resolve_address};
use nf_app_core::schema;
use serde_json::{json, Value};

fn store() -> Value {
    json!({
        "orders": [
            {"id": "po_alpha", "revision": 2, "title": "新标题", "state": "released",
             "canonical_digest": "b".repeat(64), "slots": ["SLT-01", "brief space"]},
            {"id": "po_arch", "revision": 1, "title": "旧单", "state": "archived",
             "canonical_digest": "c".repeat(64), "slots": []}
        ],
        "revisions": [
            {"id": "po_alpha", "revision": 1, "title": "旧标题", "state": "released",
             "canonical_digest": "a".repeat(64), "slots": ["SLT-01"]}
        ],
        "runs": [
            {"order_id": "po_alpha", "revision": 2, "run_key": "r2-01", "run_id": "aaaa",
             "run_dir": "runs/po_alpha/r2-01", "plan_digest": "d".repeat(64)},
            {"order_id": "po_alpha", "revision": 2, "run_key": "r2-02", "run_id": "aaaa",
             "run_dir": "runs/po_alpha/r2-02", "plan_digest": "d".repeat(64)}
        ],
        "documents": [
            {"id": "doc_01", "title": "文档", "digest": "e".repeat(64),
             "blocks": [{"id": "b_42", "digest": "f".repeat(64)}]}
        ],
        "modules": [
            {"id": "m1", "version": "1.0.0", "digest": "1".repeat(64)},
            {"id": "m1", "version": "1.2.0", "digest": "2".repeat(64)}
        ],
        "assets": [{"id": "asset-1", "digest": "3".repeat(64)}],
        "aliases": [],
        "forbidden": ["nf://order/po_secret"]
    })
}

fn resolve(addr: &str) -> Value {
    let out = resolve_address(addr, &store());
    let issues = schema::validate("nf-address-result", &out);
    assert!(issues.is_empty(), "result schema: {:?}", issues);
    out
}

#[test]
fn parse_canonicalizes_and_roundtrips_special_ids() {
    let p = parse_address("NF://ORDER/po_alpha@1").unwrap();
    assert_eq!(p.uri, "nf://order/po_alpha@1");
    assert_eq!(p.kind, "order");
    assert_eq!(p.id, "po_alpha");
    assert_eq!(p.pin_kind.as_deref(), Some("revision"));
    assert_eq!(p.pin_value.as_deref(), Some("1"));

    // 中文 / 空格 / 百分号 / 斜杠 → roundtrip
    let raw = "文档 100%/a b";
    let enc = nf_app_core::address::pct_encode(raw);
    let uri = format!("nf://document/{enc}");
    let p2 = parse_address(&uri).unwrap();
    assert_eq!(p2.id, raw);
    assert_eq!(p2.uri, uri);
    // encoding 变体（小写 hex）解析到同一 canonical
    let lower = "nf://document/%e6%96%87%e6%a1%a3";
    let p3 = parse_address(lower).unwrap();
    assert!(p3.uri.starts_with("nf://document/%E6%96%87%E6%A1%A3"));
    // unreserved 的 %XX 与裸字符等价
    assert_eq!(parse_address("nf://order/%70o_alpha").unwrap().uri, "nf://order/po_alpha");
    // 无 prefix 的 order 地址 + 子路径
    let p4 = parse_address("nf://order/po_alpha@1/slot/SLT-01").unwrap();
    assert_eq!(p4.subpath, vec![("slot".to_string(), "SLT-01".to_string())]);
    let p5 = parse_address("nf://order/po_alpha@1/slot/brief%20space").unwrap();
    assert_eq!(p5.subpath[0].1, "brief space");
    assert_eq!(p5.uri, "nf://order/po_alpha@1/slot/brief%20space");
    // 规范对象过 schema
    let env = run_ok("address-parse", &json!({"address": "nf://order/po_alpha@1/slot/SLT-01"}));
    assert_eq!(schema::validate("nf-object-address", &env).len(), 0);
}

#[test]
fn invalid_syntax_is_rejected_with_nf_addr_001() {
    let bads = [
        "", "http://order/po_alpha", "nf://order", "nf://order/", "nf://order//x",
        "nf://order/..", "nf://order/%2e%2e", "nf://order/C%3A", "nf://order/%2Fetc%2Fpasswd",
        "nf://order/po_alpha@0", "nf://order/po_alpha@x", "nf://order/po_alpha%GG",
        "nf://order/po_alpha?q=1", "nf://order/po_alpha#frag", "nf://order/po_alpha/a/b",
        "nf://order/po_alpha/slot/x/slot/y", "nf://document/doc_01/bogus/x",
        "nf://slot/SLT-01", "nf://run/r1", "nf://order/po_alpha/%2e%2e",
        "nf://order/po_alpha@", "nf://order/@1",
    ];
    for b in bads {
        assert!(parse_address(b).is_err(), "应被拒: {b}");
    }
    let long = format!("nf://order/{}", "a".repeat(300));
    assert!(parse_address(&long).is_err(), "超长 id 应被拒");
    let env = dispatch("address-parse", &json!({"address": "nf://order/.."}));
    assert_eq!(env.exit, 1);
    assert_eq!(env.error.as_ref().unwrap()["code"], "NF-ADDR-001");
    // resolve 对非法地址返回结构化 state=invalid（不是裸错）
    let r = resolve("nf://order/%2e%2e");
    assert_eq!(r["state"], "invalid");
    assert_eq!(r["code"], "NF-ADDR-001");
    assert!(!r["message"].as_str().unwrap().is_empty());
    assert!(!r["fix"].as_str().unwrap().is_empty());
}

#[test]
fn order_resolution_pins_revisions_and_never_falls_back() {
    let head = resolve("nf://order/po_alpha");
    assert_eq!(head["state"], "resolved");
    assert_eq!(head["object"]["revision"], 2);
    assert_eq!(head["object"]["canonical_digest"], "b".repeat(64));
    // 改标题不改地址（store 里的 title 不是地址的一部分）
    assert!(!head["address"].as_str().unwrap().contains("新标题"));

    let old = resolve("nf://order/po_alpha@1");
    assert_eq!(old["state"], "resolved");
    assert_eq!(old["object"]["revision"], 1);
    assert_eq!(old["object"]["canonical_digest"], "a".repeat(64));
    assert_ne!(head["object"]["canonical_digest"], old["object"]["canonical_digest"]);

    // pin 不存在 → invalid，绝不回退到 head
    let bad = resolve("nf://order/po_alpha@3");
    assert_eq!(bad["state"], "invalid");
    assert_eq!(bad["code"], "NF-ADDR-003");
    assert!(bad["object"].is_null(), "pin 不存在不得返回 head 对象");

    let missing = resolve("nf://order/po_nope");
    assert_eq!(missing["state"], "missing");
    assert_eq!(missing["code"], "NF-ADDR-002");

    let retired = resolve("nf://order/po_arch");
    assert_eq!(retired["state"], "retired");
    assert_eq!(retired["code"], "NF-ADDR-006");
}

#[test]
fn slots_and_runs_are_scoped_addresses_without_collapsing_duplicate_run_ids() {
    let s = resolve("nf://order/po_alpha@2/slot/SLT-01");
    assert_eq!(s["state"], "resolved");
    assert_eq!(s["object"]["kind"], "slot");
    assert_eq!(s["object"]["id"], "SLT-01");
    assert_eq!(s["object"]["order_id"], "po_alpha");
    let sp = resolve("nf://order/po_alpha@2/slot/brief%20space");
    assert_eq!(sp["state"], "resolved");
    assert_eq!(sp["object"]["id"], "brief space");
    let sn = resolve("nf://order/po_alpha@2/slot/NOPE");
    assert_eq!(sn["state"], "missing");

    let r1 = resolve("nf://order/po_alpha@2/run/r2-01");
    let r2 = resolve("nf://order/po_alpha@2/run/r2-02");
    assert_eq!(r1["state"], "resolved");
    assert_eq!(r2["state"], "resolved");
    assert_eq!(r1["object"]["run_id"], r2["object"]["run_id"], "同 plan 的 run_id 可相同");
    assert_ne!(r1["object"]["id"], r2["object"]["id"], "不同 run_key 不得合并");
    assert_ne!(r1["object"]["canonical_digest"], r2["object"]["canonical_digest"]);
    assert_ne!(r1["address"], r2["address"]);
    let rn = resolve("nf://order/po_alpha@2/run/r9-99");
    assert_eq!(rn["state"], "missing");
}

#[test]
fn document_block_module_asset_resolution() {
    let d = resolve("nf://document/doc_01");
    assert_eq!(d["state"], "resolved");
    assert_eq!(d["object"]["kind"], "document");
    let b = resolve("nf://document/doc_01/block/b_42");
    assert_eq!(b["state"], "resolved");
    assert_eq!(b["object"]["kind"], "block");
    assert_eq!(b["object"]["document"], "doc_01");
    let bn = resolve("nf://document/doc_01/block/nope");
    assert_eq!(bn["state"], "missing");
    // document digest pin 不符 → invalid
    let dp = resolve(&format!("nf://document/doc_01@{}", "0".repeat(64)));
    assert_eq!(dp["state"], "invalid");
    assert_eq!(dp["code"], "NF-ADDR-003");

    let m = resolve("nf://module/m1@1.0.0");
    assert_eq!(m["state"], "resolved");
    assert_eq!(m["object"]["version"], "1.0.0");
    let mh = resolve("nf://module/m1");
    assert_eq!(mh["state"], "resolved");
    assert_eq!(mh["object"]["version"], "1.2.0", "unpinned 取当前最高版本");
    let mv = resolve("nf://module/m1@9.9.9");
    assert_eq!(mv["state"], "invalid");
    assert_eq!(mv["code"], "NF-ADDR-003");

    let a = resolve("nf://asset/asset-1");
    assert_eq!(a["state"], "resolved");
    assert_eq!(a["object"]["canonical_digest"], "3".repeat(64));
    let bydigest = resolve(&format!("nf://asset/{}", "3".repeat(64)));
    assert_eq!(bydigest["state"], "resolved");
    assert_eq!(bydigest["object"]["id"], "asset-1");
    let apin = resolve(&format!("nf://asset/asset-1@{}", "4".repeat(64)));
    assert_eq!(apin["state"], "invalid");
}

#[test]
fn forbidden_state_and_alias_add_rules() {
    let f = resolve("nf://order/po_secret");
    assert_eq!(f["state"], "forbidden");
    assert_eq!(f["code"], "NF-ADDR-005");
    assert!(f["object"].is_null(), "forbidden 不可泄露对象");
    assert!(f["message"].as_str().unwrap().contains("forbidden"));

    // 登记 alias: po_legacy → po_alpha@2
    let alias = json!({"from": "nf://order/po_legacy", "to": "nf://order/po_alpha@2",
                       "reason": "identity moved", "at": "2026-12-16T00:00:00Z", "by": "user"});
    let out = run_ok("address-alias-add", &json!({"aliases": [], "alias": alias, "store": store()}));
    assert_eq!(out["count"], 1);
    let aliases = out["aliases"].clone();
    assert_eq!(aliases[0]["schema"], "nf-address-alias/1");
    assert_eq!(aliases[0]["from"], "nf://order/po_legacy");

    let mut s2 = store();
    s2["aliases"] = aliases.clone();
    let moved = resolve_address("nf://order/po_legacy", &s2);
    assert_eq!(schema::validate("nf-address-result", &moved).len(), 0);
    assert_eq!(moved["state"], "moved");
    assert_eq!(moved["successor"], "nf://order/po_alpha@2");
    assert_eq!(moved["object"]["revision"], 2);
    // successor 本身 resolved
    let succ = resolve_address("nf://order/po_alpha@2", &s2);
    assert_eq!(succ["state"], "resolved");

    // 覆盖 from → 拒
    let dup = dispatch("address-alias-add", &json!({"aliases": aliases, "alias": alias, "store": store()}));
    assert_eq!(dup.exit, 1);
    assert_eq!(dup.error.as_ref().unwrap()["code"], "NF-ADDR-004");
    // 成环 → 拒
    let cycle = json!({"from": "nf://order/po_alpha@2", "to": "nf://order/po_legacy",
                       "reason": "c", "at": "2026-12-16T00:00:00Z", "by": "user"});
    let cyc = dispatch("address-alias-add", &json!({"aliases": aliases, "alias": cycle, "store": store()}));
    assert_eq!(cyc.exit, 1);
    assert_eq!(cyc.error.as_ref().unwrap()["code"], "NF-ADDR-004");
    // kind 不一致 → 拒
    let wm = json!({"from": "nf://document/x", "to": "nf://order/po_alpha@2",
                    "reason": "c", "at": "2026-12-16T00:00:00Z", "by": "user"});
    let w = dispatch("address-alias-add", &json!({"aliases": [], "alias": wm}));
    assert_eq!(w.exit, 1);
    // 目标不存在（给 store）→ 拒
    let tm = json!({"from": "nf://order/po_new", "to": "nf://order/po_nope",
                    "reason": "c", "at": "2026-12-16T00:00:00Z", "by": "user"});
    let t = dispatch("address-alias-add", &json!({"aliases": [], "alias": tm, "store": store()}));
    assert_eq!(t.exit, 1);
    assert_eq!(t.error.as_ref().unwrap()["code"], "NF-ADDR-004");
}

#[test]
fn index_enumerates_and_is_deterministic() {
    let out = run_ok("address-index", &json!({"store": store()}));
    assert_eq!(out["schema"], "nf-address-index/1");
    let list: Vec<&str> = out["addresses"].as_array().unwrap().iter().map(|x| x.as_str().unwrap()).collect();
    assert!(list.contains(&"nf://order/po_alpha@1"));
    assert!(list.contains(&"nf://order/po_alpha@2/slot/SLT-01"));
    assert!(list.contains(&"nf://order/po_alpha@2/run/r2-01"));
    assert!(list.contains(&"nf://document/doc_01/block/b_42"));
    assert!(list.contains(&"nf://module/m1@1.2.0"));
    assert!(list.contains(&"nf://asset/asset-1"));
    assert_eq!(out["count"], list.len());
    let out2 = run_ok("address-index", &json!({"store": store()}));
    assert_eq!(out, out2, "index 必须确定性");
    // 每个地址都能解析（resolved/moved 之一）
    for a in list {
        let r = resolve(a);
        assert!(
            r["state"] == "resolved" || r["state"] == "moved" || r["state"] == "retired",
            "index 地址应可解析（archived 为 retired）: {a} -> {}",
            r["state"]
        );
    }
}

#[test]
fn address_perf_budget_100k_index_resolve_and_failure() {
    if std::env::var("NF_RUN_ADDRESS_PERF").ok().as_deref() != Some("1") {
        return;
    }
    use std::time::Instant;
    let mut assets: Vec<Value> = Vec::with_capacity(100_000);
    for i in 0..100_000u32 {
        assets.push(json!({"id": format!("asset-{i:06}"), "digest": format!("{:064x}", i)}));
    }
    let store = json!({"assets": assets});
    let t0 = Instant::now();
    let idx = run_ok("address-index", &json!({"store": store}));
    let idx_ms = t0.elapsed().as_secs_f64() * 1000.0;
    assert_eq!(idx["count"], 100_000);
    assert!(idx_ms <= 2000.0, "index 100k 应 <= 2000ms，实际 {idx_ms}");

    let mut ms: Vec<f64> = Vec::new();
    for i in 0..20u32 {
        let a = format!("nf://asset/asset-{:06}", i * 1000);
        let t = Instant::now();
        let r = resolve_address(&a, &store);
        ms.push(t.elapsed().as_secs_f64() * 1000.0);
        assert_eq!(r["state"], "resolved");
    }
    ms.sort_by(|a, b| a.partial_cmp(b).unwrap());
    let p95 = ms[(ms.len() as f64 * 0.95).ceil() as usize - 1];
    assert!(p95 <= 20.0, "单地址 resolve p95 应 <= 20ms，实际 {p95} {ms:?}");

    let mut fail: Vec<f64> = Vec::new();
    for _ in 0..20 {
        let t = Instant::now();
        let r = resolve_address("nf://order/..", &store);
        fail.push(t.elapsed().as_secs_f64() * 1000.0);
        assert_eq!(r["state"], "invalid");
    }
    fail.sort_by(|a, b| a.partial_cmp(b).unwrap());
    let f95 = fail[(fail.len() as f64 * 0.95).ceil() as usize - 1];
    assert!(f95 <= 5.0, "失败路径 p95 应 <= 5ms，实际 {f95} {fail:?}");
    println!("ADDRESS PERF index_100k_ms={idx_ms:.1} resolve_p95_ms={p95:.3} fail_p95_ms={f95:.3}");
}
