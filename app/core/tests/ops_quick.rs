//! quick-assemble：草稿 → 投影 → plan → assemble（复用既有引擎）。

#[path = "common/mod.rs"]
mod common;

use common::*;
use serde_json::json;
use std::fs;

#[test]
fn quick_assemble_renders_sections_and_slots() {
    let d = run_ok(
        "draft-create",
        &json!({"title": "演示", "text": "# 开篇\n\n正文甲\n\n## 结尾\n\n正文乙"}),
    );
    let out = run_ok("quick-assemble", &json!({"draft": d}));
    assert_eq!(out["meta"]["schema"], "nf-assemble-result/1");
    assert!(out["markdown"].as_str().unwrap().contains("开篇"));
    assert!(out["markdown"].as_str().unwrap().contains("正文甲"));
    assert!(out["markdown"].as_str().unwrap().contains("正文乙"));
    assert_eq!(out["spec"]["schema"], "nf-md-spec/1");
    assert_eq!(out["plan"]["schema"], "nf-assembly-plan/1");
}

/// A11：块类型必须影响导出 markdown，而不是所有非标题块都退化成段落。
#[test]
fn quick_assemble_renders_block_types_as_markdown() {
    let d = run_ok(
        "draft-create",
        &json!({
            "title": "富块",
            "blocks": [
                {"id": "b_01", "type": "heading", "text": "开篇", "level": 1},
                {"id": "b_02", "type": "paragraph", "text": "正文甲"},
                {"id": "b_03", "type": "quote", "text": "引用行一\n引用行二"},
                {"id": "b_04", "type": "list", "text": "甲\n乙"},
                {"id": "b_05", "type": "code", "text": "let x = 1;"},
                {"id": "b_06", "type": "table", "text": "列A,列B\n1,2"},
                {"id": "b_07", "type": "divider", "text": ""},
                {"id": "b_08", "type": "image", "text": "![图](data:image/png;base64,AAAA)"}
            ]
        }),
    );
    let out = run_ok("quick-assemble", &json!({"draft": d}));
    let md = out["markdown"].as_str().unwrap();
    assert!(md.contains("开篇"), "标题不能丢：{md}");
    assert!(md.contains("正文甲"), "正文不能丢：{md}");
    assert!(
        md.contains("> 引用行一") && md.contains("> 引用行二"),
        "引用要变 blockquote：{md}"
    );
    assert!(
        md.contains("- 甲") && md.contains("- 乙"),
        "列表要变列表项：{md}"
    );
    assert!(
        md.contains("let x = 1;") && md.contains("```"),
        "代码要有围栏：{md}"
    );
    assert!(
        md.contains("| 列A | 列B |") && md.contains("|---|---|"),
        "表格要变表格：{md}"
    );
    assert!(md.contains("\n---"), "分隔线要保留：{md}");
    assert!(
        md.contains("data:image/png;base64,AAAA"),
        "图片 markdown 不能丢：{md}"
    );
}

/// 公式与图表：槽位 kind 是 text，必须在 quick 层先渲染成围栏。
#[test]
fn quick_assemble_renders_math_and_diagram_fences() {
    let d = run_ok(
        "draft-create",
        &json!({
            "title": "公式图",
            "blocks": [
                {"id": "b_01", "type": "paragraph", "text": "前言"},
                {"id": "b_02", "type": "math", "text": "a+b"},
                {"id": "b_03", "type": "diagram", "text": "graph TD\nA-->B"}
            ]
        }),
    );
    let out = run_ok("quick-assemble", &json!({"draft": d}));
    let md = out["markdown"].as_str().unwrap();
    assert!(md.contains("$$\na+b\n$$"), "公式应包 $$：{md}");
    assert!(md.contains("```mermaid"), "图表应包 mermaid 围栏：{md}");
    assert!(md.contains("graph TD"), "图表源码不能丢：{md}");
}

/// A11：标题层级必须随块走（# T1 与 ### T3 同时出现），不能统一成 heading_level。
#[test]
fn quick_assemble_preserves_heading_levels() {
    let d = run_ok(
        "draft-create",
        &json!({
            "title": "层级",
            "blocks": [
                {"id": "b_01", "type": "heading", "text": "T1", "level": 1},
                {"id": "b_02", "type": "paragraph", "text": "正文一"},
                {"id": "b_03", "type": "heading", "text": "T3", "level": 3},
                {"id": "b_04", "type": "paragraph", "text": "正文二"}
            ]
        }),
    );
    let out = run_ok("quick-assemble", &json!({"draft": d}));
    let md = out["markdown"].as_str().unwrap();
    assert!(
        md.lines().any(|l| l.trim_end() == "# T1"),
        "H1 标题要保真：{md}"
    );
    assert!(
        md.lines().any(|l| l.trim_end() == "### T3"),
        "H3 标题要保真：{md}"
    );
    // 投影出的 spec 也要带 level，否则后续 assemble/validate 无从得知层级。
    assert_eq!(out["spec"]["sections"][0]["level"], 1);
    assert_eq!(out["spec"]["sections"][1]["level"], 3);
}

#[test]
fn quick_assemble_is_deterministic() {
    let d = run_ok("draft-create", &json!({"title": "t", "text": "# 一\n\n甲"}));
    let one = run_ok("quick-assemble", &json!({"draft": d.clone()}));
    let two = run_ok("quick-assemble", &json!({"draft": d}));
    assert_eq!(one["markdown"], two["markdown"]);
    assert_eq!(one["meta"]["digest"], two["meta"]["digest"]);
}

/// A6：quick-assemble 必须把「槽位在 markdown 里的位置」以 placements 暴露出来，
/// 且切出来的子串就是该槽位渲染后的内容（UTF-16 口径，供 Android 直接 String 索引）。
#[test]
fn quick_assemble_exposes_slot_placements() {
    let d = run_ok(
        "draft-create",
        &json!({
            "title": "定位",
            "blocks": [
                {"id": "b_01", "type": "heading", "text": "开篇", "level": 1},
                {"id": "b_02", "type": "paragraph", "text": "正文甲"},
                {"id": "b_03", "type": "quote", "text": "引用一"}
            ]
        }),
    );
    let out = run_ok("quick-assemble", &json!({"draft": d}));
    let markdown = out["markdown"].as_str().unwrap();
    let units: Vec<u16> = markdown.encode_utf16().collect();
    let placements = out["placements"]
        .as_array()
        .expect("quick-assemble 必须返回 placements");
    assert!(!placements.is_empty(), "placements 不该为空");

    // 至少能按 block 的渲染结果对上：正文甲、"> 引用一" 必须能被某个 span 精确切出。
    let slices: Vec<String> = placements
        .iter()
        .map(|p| {
            let start = p["start"].as_u64().unwrap() as usize;
            let end = p["end"].as_u64().unwrap() as usize;
            assert!(end <= units.len(), "placement 越界：{start}..{end}");
            String::from_utf16(&units[start..end]).unwrap()
        })
        .collect();
    assert!(
        slices.iter().any(|s| s == "正文甲"),
        "缺「正文甲」的 span：{slices:?}"
    );
    assert!(
        slices.iter().any(|s| s == "> 引用一"),
        "quote 渲染结果缺 span：{slices:?}"
    );

    // 每个 placement 都要落在 markdown 里，且 start<end、section/slot 字段齐全。
    for p in placements {
        assert!(p["start"].as_u64().unwrap() < p["end"].as_u64().unwrap());
        assert!(p["slot"].as_str().unwrap().starts_with("SLT-"));
        assert!(p["section"].as_str().unwrap().starts_with("SEC-"));
    }
}

#[test]
fn workbench_v2_emits_plan2_and_assembles() {
    let d = run_ok(
        "draft-create",
        &json!({"title": "工作台报告", "text": "# 标题\n\n正文甲\n\n正文乙"}),
    );
    let out = run_ok("workbench-assemble-v2", &json!({"draft": d}));
    assert_eq!(out["plan"]["schema"], "nf-assembly-plan/2");
    assert_eq!(out["meta"]["schema"], "nf-assemble-result/1");
    let md = out["markdown"].as_str().unwrap();
    assert!(md.contains("标题"));
    assert!(md.contains("正文甲"));
    let cited = run_ok("workbench-assemble-v2", &json!({
        "draft": d.clone(),
        "claims": [{"id":"c1","text":"正文甲","sentence":"正文甲"}]
    }));
    let cited_md = cited["markdown"].as_str().unwrap();
    assert!(cited_md.contains("正文甲 [^c1]"), "{cited_md}");
    assert!(cited_md.contains("[^c1]: 正文甲"), "{cited_md}");
    let dup = run_ok("workbench-assemble-v2", &json!({
        "draft": run_ok("draft-create", &json!({"title":"dup","text":"正文甲

正文甲"})),
        "claims": [
            {"id":"c1","text":"正文甲","sentence":"正文甲"},
            {"id":"c2","text":"正文甲","sentence":"正文甲"}
        ]
    }));
    let dup_md = dup["markdown"].as_str().unwrap();
    let p1 = dup_md.find("[^c1]").unwrap();
    let p2 = dup_md.find("[^c2]").unwrap();
    assert!(p1 < p2, "重复 claim 应引用不同位置：{dup_md}");
    assert_eq!(out["plan"]["steps"].as_array().unwrap().len(), 2, "{}", out["plan"]);
    assert_eq!(out["plan"]["steps"][0]["executor"], "module");
    assert_eq!(out["plan"]["steps"][1]["executor"], "gate");
}

#[test]
fn agent_report_respects_read_only_policy() {
    let d = run_ok("draft-create", &json!({"title": "Agent", "text": "# 标题\n\n正文"}));
    let safe = json!({
        "schema": "nf-agent-policy/1", "id": "policy-main", "default_profile": "safe",
        "os_scope": "workspace", "audit": "off", "evidence": true,
        "disclaimer": {"accepted": false}
    });
    let out = run_ok("agent-report-v2", &json!({"draft": d.clone(), "policy": safe.clone()}));
    assert_eq!(out["plan"]["schema"], "nf-assembly-plan/2");
    assert!(out["markdown"].as_str().unwrap().contains("正文"));

    let dir = std::path::PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("target").join(format!("agent-report-{}", std::process::id()));
    let _ = fs::remove_dir_all(&dir);
    fs::create_dir_all(&dir).unwrap();
    let err = run_err(
        "agent-report-v2",
        &json!({"draft": d.clone(), "policy": safe, "out_dir": dir.to_string_lossy()}),
        2,
        "NF-E-003",
    );
    assert_eq!(err.error.unwrap()["code"], "NF-E-003");

    let balanced = json!({
        "schema": "nf-agent-policy/1", "id": "policy-main", "default_profile": "balanced",
        "os_scope": "workspace", "audit": "auto", "evidence": true,
        "disclaimer": {"accepted": false}
    });
    let exported = run_ok("agent-report-v2", &json!({
        "draft": d, "policy": balanced, "out_dir": dir.to_string_lossy(), "title": "Agent report"
    }));
    assert_eq!(exported["export"]["schema"], "nf-export-manifest/1");
    let _ = fs::remove_dir_all(&dir);
}

#[test]
fn workbench_plan2_runs_as_checkpoint() {
    let d = run_ok("draft-create", &json!({"title": "Run", "text": "# 标题\n\n正文"}));
    let assembled = run_ok("workbench-assemble-v2", &json!({"draft": d}));
    let run_dir = std::path::PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("target").join(format!("workbench-run-{}", std::process::id()));
    let _ = fs::remove_dir_all(&run_dir);
    fs::create_dir_all(&run_dir).unwrap();
    let run = run_ok("assemble-run", &json!({
        "plan": assembled["plan"].clone(), "run_dir": run_dir.to_string_lossy(), "mode": "all"
    }));
    assert_eq!(run["schema"], "nf-run/1");
    assert!(run["status"].is_string());
    let _ = fs::remove_dir_all(&run_dir);
}

#[test]
fn workbench_v2_uses_requested_module() {
    let d = run_ok("draft-create", &json!({"title": "M", "text": "# 标题\n\n正文"}));
    let out = run_ok("workbench-assemble-v2", &json!({
        "draft": d,
        "module": {"schema": "nf-module/1", "id": "mod-custom", "version": "2.0.0", "title": "自定义", "kind": "section"}
    }));
    assert_eq!(out["plan"]["modules"][0]["id"], "mod-custom");
    assert_eq!(out["plan"]["modules"][0]["version"], "2.0.0");
}

#[test]
fn workbench_assembly_accepts_explicit_slot_inputs() {
    let draft = run_ok(
        "draft-create",
        &json!({"title": "T", "text": "# A\n\n正文\n"}),
    );
    let first = run_ok("workbench-assemble-v2", &json!({"draft": draft.clone()}));
    let slot = first["spec"]["slots"][0]["id"].as_str().unwrap().to_string();
    let mut inputs = serde_json::Map::new();
    inputs.insert(slot.clone(), json!("ASSET BODY"));
    let second = run_ok(
        "workbench-assemble-v2",
        &json!({"draft": draft, "inputs": inputs}),
    );
    let markdown = second["markdown"].as_str().unwrap();
    assert!(markdown.contains("ASSET BODY"), "markdown={markdown}");
}
