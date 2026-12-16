//! V6-03 S1/S2：nf-provenance/1 / nf-source-card/1 构建 + 校验 + 来源卡 + 状态解释。

#[path = "common/mod.rs"]
mod common;

use common::*;
use nf_app_core::canonical::{digest_with_excludes, sha256_hex};
use nf_app_core::fixtures;
use nf_app_core::production_order as po;
use nf_app_core::schema;
use serde_json::{json, Value};

const AT: &str = "2026-12-15T20:00:00+08:00";

fn order() -> Value {
    let texts = json!({"SLT-01": "法师", "SLT-02": "塔", "SLT-03": "正文内容。"});
    let mut inputs: Vec<Value> = Vec::new();
    for (slot, text) in texts.as_object().unwrap() {
        inputs.push(json!({"slot": slot, "uri": format!("{slot}.md"), "digest": sha256_hex(text.as_str().unwrap().as_bytes()), "kind": "text"}));
    }
    let doc = po::new_draft("po_explain-0001", "解释测试单", AT).unwrap();
    let patch = json!({
        "inputs": inputs,
        "recipe": {"id": "creator-pack", "version": "1.2.0", "digest": "b".repeat(64)},
        "parameters": {"language": "zh-CN"},
        "targets": [{"form": "longform", "format": "docx", "profile": "default", "required": true}],
        "gates": [{"id": "preflight", "mode": "block"}]
    });
    let doc = po::edit_draft(doc, &patch, AT, "user").unwrap();
    po::release(doc, AT, "user").unwrap()
}

fn plan() -> Value {
    let mut p = json!({
        "schema": "nf-assembly-plan/2",
        "pipeline": {"id": "demo", "version": "2.0.0", "digest": "4a".repeat(32)},
        "steps": [
            {"id": "S01", "node": "N02", "stage": "N01", "executor": "module", "module": "mod-a", "weight": 40,
             "inputs": ["SLT-01", "SLT-02", "tone"], "outputs": ["SLT-01", "SLT-02"], "params": {"tone": "冷静"}},
            {"id": "S02", "node": "N03", "stage": "N01", "executor": "module", "module": "mod-b", "weight": 30,
             "inputs": ["SLT-01", "tone"], "outputs": ["SLT-03"]},
            {"id": "S03", "node": "N04", "stage": "N01", "executor": "gate", "weight": 10,
             "inputs": ["SLT-03"], "outputs": [], "gate": {"prompt": "确认可用？", "block_on": "always"}}
        ],
        "modules": [{"id": "mod-a", "version": "1.0.0", "digest": "a".repeat(64)},
                    {"id": "mod-b", "version": "1.0.0", "digest": "c".repeat(64)}],
        "assets": [{"key": "tone", "version": "1.0.0", "digest": "d".repeat(64)}],
        "slots": ["SLT-01", "SLT-02", "SLT-03"],
        "output": {"form": "md", "path": "result.md"},
        "fallback": {"on_failure": "abort", "max_retries": 0},
        "settings": {"seed": 42},
        "provenance": {"graph_digest": "a".repeat(64), "parent_digest": "", "revision": 0, "author": "ai"}
    });
    let d = digest_with_excludes(&p, &["digest".to_string()]).unwrap();
    p["digest"] = json!(d);
    p
}

fn assemble_with_prov() -> Value {
    run_ok("assemble", &json!({
        "plan": plan(), "spec": fixtures::spec(),
        "inputs": {"SLT-01": "法师", "SLT-02": "塔", "SLT-03": "正文内容。"},
        "with_spans": true, "with_provenance": true, "order": order()
    }))
}

#[test]
fn provenance_covers_every_fragment_and_has_source_chain() {
    let r = assemble_with_prov();
    let prov = &r["provenance"];
    assert_eq!(prov["schema"], "nf-provenance/1");
    assert!(schema::validate("nf-provenance", prov).is_empty(), "{:?}", schema::validate("nf-provenance", prov));
    let frags = prov["fragments"].as_array().unwrap();
    assert_eq!(frags.len(), 3, "三个槽位片段各一");
    let units: Vec<u16> = r["markdown"].as_str().unwrap().encode_utf16().collect();
    for f in frags {
        let s = f["start"].as_u64().unwrap() as usize; let e = f["end"].as_u64().unwrap() as usize;
        let q = String::from_utf16(&units[s..e]).unwrap();
        assert_eq!(q, f["quote"].as_str().unwrap());
        assert_eq!(sha256_hex(q.as_bytes()), f["text_digest"].as_str().unwrap());
        assert!(f["fragment_id"].as_str().unwrap().starts_with("frag_"));
    }
    assert_eq!(frags[0]["generated_by"], "act:S01");
    assert_eq!(frags[1]["generated_by"], "act:S01");
    assert_eq!(frags[2]["generated_by"], "act:S02");
    let ents = prov["entities"].as_array().unwrap();
    assert!(ents.iter().any(|e| e["id"] == "entity:input:SLT-01" && e["kind"] == "input"));
    assert!(ents.iter().any(|e| e["id"] == "entity:asset:tone"));
    assert!(ents.iter().any(|e| e["id"] == "entity:variable:S01:tone"));
    assert!(ents.iter().any(|e| e["id"] == "entity:gate:S03"));
    let edges = prov["edges"].as_array().unwrap();
    assert!(edges.iter().any(|e| e["rel"] == "wasGeneratedBy" && e["from"] == frags[0]["fragment_id"]));
    assert!(edges.iter().any(|e| e["rel"] == "used" && e["to"] == "entity:input:SLT-01" && e["role"] == "slot:SLT-01"));
    assert!(edges.iter().any(|e| e["rel"] == "wasAttributedTo"));
    // 覆盖：check 通过，coverage 100%
    let chk = run_ok("assemble-explain-check", &json!({"provenance": prov, "order": order(), "plan": plan(), "artifact": r["markdown"]}));
    assert_eq!(chk["verdict"], "pass", "{chk}");
    assert_eq!(chk["coverage"]["total"], 3);
    assert_eq!(chk["coverage"]["explained"], 3);
    assert!(chk["coverage"]["unexplained"].as_array().unwrap().is_empty());
    let cov = run_ok("assemble-explain", &json!({"provenance": prov}));
    assert_eq!(cov["schema"], "nf-explain-coverage/1");
    assert_eq!(cov["total"], 3);
    // 确定性：同 order/plan 再 assemble 一次 → 同 provenance_digest，整图逐字段相等。
    let r2 = assemble_with_prov();
    assert_eq!(r["provenance"], r2["provenance"]);
    assert_eq!(r["provenance"]["provenance_digest"], prov["provenance_digest"]);
}

#[test]
fn source_card_has_six_categories_and_links() {
    let r = assemble_with_prov();
    let prov = &r["provenance"];
    let fid = prov["fragments"][0]["fragment_id"].as_str().unwrap();
    let card = run_ok("assemble-explain", &json!({"provenance": prov, "fragment_id": fid}));
    assert_eq!(card["schema"], "nf-source-card/1");
    assert!(schema::validate("nf-source-card", &card).is_empty(), "{:?}", schema::validate("nf-source-card", &card));
    assert_eq!(card["fragment_id"], fid);
    assert_eq!(card["slots"][0]["slot"], "SLT-01");
    assert_eq!(card["module"]["id"], "mod-a");
    assert_eq!(card["module"]["version"], "1.0.0");
    assert!(card["assets"].as_array().unwrap().iter().any(|a| a["key"] == "tone"));
    assert!(card["variables"].as_array().unwrap().iter().any(|v| v["name"] == "tone"));
    assert_eq!(card["transforms"][0]["step"], "S01");
    assert!(card.get("gate").is_some());
    assert_eq!(card["gate"], Value::Null);
    assert_eq!(card["anchor"]["quote"], "法师");
    assert_eq!(card["provenance_digest"], prov["provenance_digest"]);
    let links = card["links"].as_array().unwrap();
    for kind in ["order", "plan", "input", "module", "asset", "variable", "activity", "fragment"] {
        assert!(links.iter().any(|l| l["kind"] == kind), "缺 link kind {kind}: {links:?}");
    }
    // 每个 link 的 ref 能在对应文档解析（这里验证非空 / 以 $ 开头的路径或 order/plan）
    for l in links { assert!(!l["ref"].as_str().unwrap().is_empty()); }
    // V6-07：links[] 附加统一地址（V6-03 原字段保留）
    assert!(links.iter().any(|l| l["kind"] == "order" && l["address"].as_str().unwrap_or("").starts_with("nf://order/po_explain-0001@1")), "{links:?}");
    assert!(links.iter().any(|l| l["kind"] == "input" && l["address"].as_str().unwrap_or("").contains("/slot/SLT-01")));
    assert!(links.iter().any(|l| l["kind"] == "module" && l["address"].as_str().unwrap_or("").starts_with("nf://module/mod-a@1.0.0")));
    assert!(links.iter().any(|l| l["kind"] == "asset" && l["address"] == "nf://asset/tone"));
    // 无源：改坏 rule，缺 producer → NF-EXPL-001 并且不落 out_dir
    let bad = { let mut p = plan(); p["steps"][0]["outputs"] = json!(["outline"]);
        p["steps"][0]["produces"] = json!(["outline"]);
        p["digest"] = json!(digest_with_excludes(&p, &["digest".to_string()]).unwrap()); p };
    let dir = tmpdir("prov_nosource");
    let env = run_err("assemble", &json!({"plan": bad, "spec": fixtures::spec(),
        "inputs": {"SLT-01": "法师", "SLT-02": "塔", "SLT-03": "正文内容。"},
        "with_provenance": true, "order": order(), "out_dir": pstr(&dir)}), 1, "NF-EXPL-001");
    assert!(env.error.as_ref().unwrap()["path"].as_str().unwrap().contains("$.spans[0]"));
    assert!(!dir.join("result.md").exists(), "无源失败不得落半份产物");
}

#[test]
fn provenance_tamper_stale_and_gate_state_are_detected() {
    let r = assemble_with_prov();
    let prov = r["provenance"].clone();
    // 改 quote（text_digest 不再对）→ check fail
    let mut t1 = prov.clone(); t1["fragments"][0]["text_digest"] = json!("0".repeat(64));
    let c1 = run_ok("assemble-explain-check", &json!({"provenance": t1}));
    assert_eq!(c1["verdict"], "fail");
    assert!(c1["issues"].as_array().unwrap().iter().any(|i| i["code"] == "NF-EXPL-002"));
    // 删 entity → 悬空边
    let mut t2 = prov.clone(); t2["entities"].as_array_mut().unwrap().pop();
    let c2 = run_ok("assemble-explain-check", &json!({"provenance": t2}));
    assert_eq!(c2["verdict"], "fail");
    assert!(c2["issues"].as_array().unwrap().iter().any(|i| i["code"] == "NF-EXPL-004"));
    // order 输入 digest 变 → stale NF-EXPL-003（check_context）
    let mut o2 = order(); o2["inputs"][0]["digest"] = json!("f".repeat(64));
    let c3 = run_ok("assemble-explain-check", &json!({"provenance": prov, "order": o2}));
    assert_eq!(c3["verdict"], "fail");
    assert!(c3["issues"].as_array().unwrap().iter().any(|i| i["code"] == "NF-EXPL-003"));
    // plan 变 → stale
    let mut p2 = plan(); p2["steps"][0]["weight"] = json!(41); p2["digest"] = json!(digest_with_excludes(&p2, &["digest".to_string()]).unwrap());
    let c4 = run_ok("assemble-explain-check", &json!({"provenance": prov, "plan": p2}));
    assert!(c4["issues"].as_array().unwrap().iter().any(|i| i["code"] == "NF-EXPL-003"));
    // gate/失败状态解释
    let dir = tmpdir("prov_state");
    let st = run_ok("assemble-run", &json!({"plan": plan(), "mode": "all", "run_dir": pstr(&dir), "order_ref": {"order_id": "po_explain-0001", "revision": 1}}));
    assert_eq!(st["status"], "awaiting_gate");
    let se = run_ok("assemble-explain-state", &json!({"run": st, "plan": plan()}));
    assert_eq!(se["schema"], "nf-state-explanation/1");
    assert_eq!(se["blocked_step"]["step"], "S03");
    assert_eq!(se["blocked_step"]["prompt"], "确认可用？");
    assert_eq!(se["blocked_step"]["block_on"], "always");
    assert_eq!(se["produced_steps"], json!(["S01", "S02"]));
    assert_eq!(se["not_produced_steps"], json!(["S03"]));
}
