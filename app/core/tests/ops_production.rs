//! 生产线 op：大纲建议 / 变体 / 三路合并 / 质量建议 / 阅读模型 / 系列计划。
//! 断言「用户可观察的结构」与确定性，不依赖模型。

#[path = "common/mod.rs"]
mod common;

use common::*;
use serde_json::json;

fn draft_from(text: &str) -> serde_json::Value {
    run_ok("draft-create", &json!({"title": "演示", "text": text}))
}

fn ids(v: &serde_json::Value) -> Vec<String> {
    v.as_array()
        .unwrap()
        .iter()
        .map(|x| x.as_str().unwrap_or("").to_string())
        .collect()
}

#[test]
fn outline_with_headings_covers_all_blocks() {
    let draft = draft_from("# 开篇\n\n第一段\n\n## 方法\n\n第二段\n\n第三段\n");
    let out = run_ok("outline-suggest", &json!({"draft": draft}));
    assert_eq!(out["schema"], "nf-outline-suggest/1");
    let outline = out["outline"].as_array().unwrap();
    assert_eq!(outline.len(), 2, "两个标题 → 两节：{outline:?}");
    assert_eq!(outline[0]["title"], "开篇");
    assert_eq!(outline[1]["title"], "方法");
    assert_eq!(outline[0]["level"], 1);
    assert_eq!(outline[1]["level"], 2);
    assert_eq!(out["coverage"]["percent"], 100);
    let covered: usize = outline
        .iter()
        .map(|o| o["block_ids"].as_array().unwrap().len())
        .sum();
    assert_eq!(covered, 5, "标题+段落共 5 块都要被覆盖");
}

#[test]
fn outline_without_headings_clusters_paragraphs() {
    let text: String = (1..=9)
        .map(|i| format!("第{i}段内容，讲一个独立要点。\n\n"))
        .collect();
    let draft = draft_from(&text);
    let out = run_ok(
        "outline-suggest",
        &json!({"draft": draft, "max_sections": 3}),
    );
    let outline = out["outline"].as_array().unwrap();
    assert!(
        outline.len() <= 3,
        "不得超过 max_sections：{}",
        outline.len()
    );
    assert_eq!(out["coverage"]["percent"], 100);
    for item in outline {
        assert!(!item["block_ids"].as_array().unwrap().is_empty());
    }
}

#[test]
fn outline_max_one_collapses_to_single_section() {
    let draft = draft_from("甲段。\n\n乙段。\n\n丙段。\n");
    let out = run_ok(
        "outline-suggest",
        &json!({"draft": draft, "max_sections": 1}),
    );
    assert_eq!(out["outline"].as_array().unwrap().len(), 1);
    assert_eq!(out["coverage"]["percent"], 100);
}

#[test]
fn variant_build_default_forms_are_schema_shaped() {
    let draft = draft_from("# 标题\n\n第一段正文，给出结论。\n\n第二段正文，给出依据。\n");
    let out = run_ok("variant-build", &json!({"draft": draft}));
    assert_eq!(out["schema"], "nf-variant/1");
    assert_eq!(out["base_digest"].as_str().unwrap().len(), 64);
    let variants = out["variants"].as_array().unwrap();
    let kinds: Vec<&str> = variants
        .iter()
        .map(|v| v["kind"].as_str().unwrap())
        .collect();
    assert_eq!(kinds, vec!["summary", "qa", "cards"]);
    for v in variants {
        assert_eq!(v["digest"].as_str().unwrap().len(), 64);
        assert!(v["chars"].as_u64().unwrap() > 0);
        assert!(v["blocks"].as_array().unwrap().len() >= 2);
    }
    assert_eq!(out["digest"].as_str().unwrap().len(), 64);
}

#[test]
fn variant_build_unknown_form_is_usage_error() {
    let draft = draft_from("正文。\n");
    run_err(
        "variant-build",
        &json!({"draft": draft, "forms": ["summary", "nope"]}),
        2,
        "NF-E-003",
    );
}

#[test]
fn variant_build_all_six_forms() {
    let draft = draft_from("# 一节\n\n甲。\n\n## 二节\n\n乙。\n");
    let forms = json!(["summary", "qa", "cards", "report", "outline", "long"]);
    let out = run_ok("variant-build", &json!({"draft": draft, "forms": forms}));
    let kinds: Vec<&str> = out["variants"]
        .as_array()
        .unwrap()
        .iter()
        .map(|v| v["kind"].as_str().unwrap())
        .collect();
    assert_eq!(kinds.len(), 6);
    assert_eq!(kinds[5], "long");
    // long 是恒等变换：块数与原文一致
    assert_eq!(out["variants"][5]["blocks"].as_array().unwrap().len(), 4);
}

#[test]
fn quality_lite_flags_long_sentences() {
    let long = format!("{}。", "这是一句特别长的话".repeat(12));
    let draft = draft_from(&format!("短句。\n\n{long}"));
    let out = run_ok("quality-lite", &json!({"draft": draft}));
    assert_eq!(out["schema"], "nf-quality-lite/1");
    assert_eq!(out["blocking"], false);
    let codes: Vec<&str> = out["issues"]
        .as_array()
        .unwrap()
        .iter()
        .map(|i| i["code"].as_str().unwrap())
        .collect();
    assert!(codes.contains(&"QL-001"), "应报长句：{codes:?}");
    assert!(out["counts"]["warn"].as_u64().unwrap() >= 1);
}

#[test]
fn quality_lite_flags_duplicate_blocks() {
    let dup = "这是一段会被复制的正文内容，长度超过二十个字，用于重复检测。";
    let draft = draft_from(&format!("{dup}\n\n{dup}\n"));
    let out = run_ok("quality-lite", &json!({"draft": draft}));
    let codes: Vec<&str> = out["issues"]
        .as_array()
        .unwrap()
        .iter()
        .map(|i| i["code"].as_str().unwrap())
        .collect();
    assert!(codes.contains(&"QL-002"), "应报重复：{codes:?}");
}

#[test]
fn quality_lite_uses_style_banned_and_glossary() {
    let draft = draft_from("我们要赋能客户，底稿先放一放。\n");
    let style = json!({
        "schema": "nf-style/1",
        "id": "st_01",
        "name": "克制",
        "banned": ["赋能"],
        "glossary": [{"term": "草稿", "aliases": ["底稿"]}]
    });
    let out = run_ok("quality-lite", &json!({"draft": draft, "style": style}));
    let codes: Vec<&str> = out["issues"]
        .as_array()
        .unwrap()
        .iter()
        .map(|i| i["code"].as_str().unwrap())
        .collect();
    assert!(codes.contains(&"QL-003"), "禁词：{codes:?}");
    assert!(codes.contains(&"QL-004"), "术语：{codes:?}");
}

#[test]
fn quality_lite_clean_draft_has_no_warn() {
    let draft = draft_from("一句短话。\n");
    let out = run_ok("quality-lite", &json!({"draft": draft}));
    assert_eq!(out["counts"]["warn"], 0);
    assert_eq!(out["counts"]["error"], 0);
}

#[test]
fn reader_render_builds_toc_and_stats() {
    let draft = draft_from("# 开篇\n\n正文一段。\n\n## 方法\n\n正文二段。\n");
    let out = run_ok("reader-render", &json!({"draft": draft}));
    assert_eq!(out["schema"], "nf-reader/1");
    let toc = out["toc"].as_array().unwrap();
    assert_eq!(toc.len(), 2);
    assert_eq!(toc[0]["title"], "开篇");
    assert_eq!(toc[1]["index"], 2);
    assert_eq!(out["stats"]["headings"], 2);
    assert_eq!(out["stats"]["blocks"], 4);
    assert!(out["stats"]["chars"].as_u64().unwrap() > 0);
    assert_eq!(out["stats"]["reading_minutes"], 1);
}

#[test]
fn draft_merge_combines_independent_edits() {
    let base = draft_from("# 标题\n\n甲段。\n\n乙段。\n");
    let ours = run_ok(
        "draft-block-op",
        &json!({"draft": base, "op": "update", "block_id": "b_02",
                "block": {"type": "paragraph", "text": "甲段（我方改）。"}}),
    );
    let theirs = run_ok(
        "draft-block-op",
        &json!({"draft": base, "op": "update", "block_id": "b_03",
                "block": {"type": "paragraph", "text": "乙段（对方改）。"}}),
    );
    let out = run_ok(
        "draft-merge",
        &json!({"base": base, "ours": ours, "theirs": theirs}),
    );
    assert_eq!(out["schema"], "nf-draft-merge/1");
    assert_eq!(out["conflicts"].as_array().unwrap().len(), 0);
    let texts: Vec<&str> = out["draft"]["blocks"]
        .as_array()
        .unwrap()
        .iter()
        .map(|b| b["text"].as_str().unwrap())
        .collect();
    assert!(texts.contains(&"甲段（我方改）。"));
    assert!(texts.contains(&"乙段（对方改）。"));
    assert_eq!(out["draft"]["digest"].as_str().unwrap().len(), 64);
}

#[test]
fn draft_merge_reports_conflict_and_keeps_ours() {
    let base = draft_from("甲段。\n\n乙段。\n");
    let ours = run_ok(
        "draft-block-op",
        &json!({"draft": base, "op": "update", "block_id": "b_01",
                "block": {"type": "paragraph", "text": "甲（我方）。"}}),
    );
    let theirs = run_ok(
        "draft-block-op",
        &json!({"draft": base, "op": "update", "block_id": "b_01",
                "block": {"type": "paragraph", "text": "甲（对方）。"}}),
    );
    let out = run_ok(
        "draft-merge",
        &json!({"base": base, "ours": ours, "theirs": theirs}),
    );
    let conflicts = out["conflicts"].as_array().unwrap();
    assert_eq!(conflicts.len(), 1);
    assert_eq!(conflicts[0]["kind"], "both-changed");
    assert_eq!(conflicts[0]["block_id"], "b_01");
    assert_eq!(out["draft"]["blocks"][0]["text"], "甲（我方）。");
}

#[test]
fn draft_merge_handles_delete_versus_modify() {
    let base = draft_from("甲段。\n\n乙段。\n\n丙段。\n");
    let ours = run_ok(
        "draft-block-op",
        &json!({"draft": base, "op": "delete", "block_id": "b_02"}),
    );
    let theirs = run_ok(
        "draft-block-op",
        &json!({"draft": base, "op": "update", "block_id": "b_02",
                "block": {"type": "paragraph", "text": "乙段（对方改）。"}}),
    );
    let out = run_ok(
        "draft-merge",
        &json!({"base": base, "ours": ours, "theirs": theirs}),
    );
    let conflicts = out["conflicts"].as_array().unwrap();
    assert_eq!(conflicts.len(), 1);
    assert_eq!(conflicts[0]["kind"], "delete-modify");
    // ours 的删除优先：不复活被删块
    let block_ids: Vec<&str> = out["draft"]["blocks"]
        .as_array()
        .unwrap()
        .iter()
        .map(|b| b["id"].as_str().unwrap())
        .collect();
    assert!(!block_ids.contains(&"b_02"));
}

#[test]
fn draft_merge_appends_new_theirs_block() {
    let base = draft_from("甲段。\n");
    let ours = base.clone();
    let theirs = run_ok(
        "draft-block-op",
        &json!({"draft": base, "op": "insert", "block": {"id": "b_09", "type": "paragraph", "text": "新增段。"}}),
    );
    let out = run_ok(
        "draft-merge",
        &json!({"base": base, "ours": ours, "theirs": theirs}),
    );
    assert_eq!(out["draft"]["blocks"].as_array().unwrap().len(), 2);
    assert_eq!(out["draft"]["blocks"][1]["id"], "b_09");
}

#[test]
fn series_plan_queues_one_job_per_input() {
    let out = run_ok(
        "series-plan",
        &json!({"title": "十篇教程", "recipe_id": "tutorial", "output_preset": "course",
                "inputs": ["第一讲", {"label": "第二讲", "values": {"SLT-01": "开场"}}]}),
    );
    assert_eq!(out["schema"], "nf-series/1");
    assert_eq!(out["inputs"].as_array().unwrap().len(), 2);
    assert_eq!(out["inputs"][1]["label"], "第二讲");
    let jobs = out["jobs"].as_array().unwrap();
    assert_eq!(jobs.len(), 2);
    for j in jobs {
        assert_eq!(j["state"], "queued");
        assert_eq!(j["kind"], "series_item");
        assert_eq!(j["progress"], 0);
        assert_eq!(j["artifacts"].as_array().unwrap().len(), 0);
    }
    assert_eq!(jobs[0]["input_ref"], "i_01");
    assert_eq!(out["digest"].as_str().unwrap().len(), 64);
}

#[test]
fn series_plan_rejects_empty_inputs() {
    run_err("series-plan", &json!({"inputs": []}), 2, "NF-E-003");
}

#[test]
fn production_ops_are_deterministic() {
    let draft = draft_from("# 标题\n\n甲段正文。\n\n乙段正文。\n");
    for (op, req) in [
        ("outline-suggest", json!({"draft": draft})),
        ("variant-build", json!({"draft": draft})),
        ("quality-lite", json!({"draft": draft})),
        ("reader-render", json!({"draft": draft})),
        ("series-plan", json!({"inputs": ["甲", "乙"]})),
    ] {
        let a = run_ok(op, &req);
        let b = run_ok(op, &req);
        assert_eq!(canon(&a), canon(&b), "{op} 两次调用必须同字节");
    }
}

#[test]
fn outline_block_ids_are_unique_and_ordered() {
    let draft = draft_from("# 一\n\n甲。\n\n## 二\n\n乙。\n\n### 三\n\n丙。\n");
    let out = run_ok("outline-suggest", &json!({"draft": draft}));
    let mut seen = Vec::new();
    for item in out["outline"].as_array().unwrap() {
        seen.extend(ids(&item["block_ids"]));
        assert_eq!(item["id"].as_str().unwrap().len() > 3, true);
    }
    assert_eq!(seen.len(), 6);
    assert_eq!(seen.first().unwrap(), "b_01");
    assert_eq!(seen.last().unwrap(), "b_06");
}

#[test]
fn outline_apply_reorders_blocks_and_persists_outline() {
    let draft = draft_from("# 甲章\n\n甲正文\n\n# 乙章\n\n乙正文\n");
    let before = draft["digest"].as_str().unwrap().to_string();
    let outline = json!([
        {"title": "乙章", "level": 1, "block_ids": ["b_03", "b_04"]},
        {"title": "甲章", "level": 1, "block_ids": ["b_01", "b_02"]}
    ]);
    let out = run_ok(
        "outline-apply",
        &json!({"draft": draft, "outline": outline}),
    );
    assert_eq!(out["schema"], "nf-draft/1");
    assert_eq!(out["outline"].as_array().unwrap().len(), 2);
    assert_eq!(out["outline"][0]["title"], "乙章");
    assert_eq!(out["outline"][1]["id"], "o_02");
    let texts: Vec<&str> = out["blocks"]
        .as_array()
        .unwrap()
        .iter()
        .map(|b| b["text"].as_str().unwrap())
        .collect();
    assert_eq!(texts, vec!["# 乙章", "乙正文", "# 甲章", "甲正文"]);
    assert_ne!(
        out["digest"].as_str().unwrap(),
        before,
        "重排后 digest 必须变化"
    );
}

#[test]
fn outline_apply_keeps_unreferenced_blocks_at_end() {
    let draft = draft_from("# 章\n\n正文\n\n尾注。\n");
    let outline = json!([
        {"title": "章", "level": 1, "block_ids": ["b_01", "b_02"]}
    ]);
    let out = run_ok(
        "outline-apply",
        &json!({"draft": draft, "outline": outline}),
    );
    assert_eq!(out["blocks"].as_array().unwrap().len(), 3);
    assert_eq!(out["blocks"][2]["text"], "尾注。");
}

#[test]
fn outline_apply_rejects_unknown_or_duplicate_block() {
    let draft = draft_from("# 章\n\n正文\n");
    let unknown = json!([{"title": "章", "block_ids": ["b_99"]}]);
    run_err(
        "outline-apply",
        &json!({"draft": draft, "outline": unknown}),
        2,
        "NF-E-003",
    );
    let dup = json!([
        {"title": "甲", "block_ids": ["b_01"]},
        {"title": "乙", "block_ids": ["b_01"]}
    ]);
    run_err(
        "outline-apply",
        &json!({"draft": draft, "outline": dup}),
        2,
        "NF-E-003",
    );
}

#[test]
fn outline_apply_without_reorder_keeps_block_order() {
    let draft = draft_from("# 甲章\n\n甲正文\n\n# 乙章\n\n乙正文\n");
    let outline = json!([
        {"title": "乙章", "block_ids": ["b_03", "b_04"]},
        {"title": "甲章", "block_ids": ["b_01", "b_02"]}
    ]);
    let out = run_ok(
        "outline-apply",
        &json!({"draft": draft, "outline": outline, "reorder": false}),
    );
    assert_eq!(out["blocks"][0]["text"], "# 甲章");
    assert_eq!(out["outline"][0]["title"], "乙章");
}

#[test]
fn export_preset_writes_manifest_and_core_formats() {
    let draft = draft_from("# 标题\n\n第一段。\n\n第二段。\n");
    let dir = tmpdir("export-preset");
    let out = run_ok(
        "export-preset",
        &json!({"draft": draft, "preset": "longform", "out_dir": pstr(&dir)}),
    );
    assert_eq!(out["schema"], "nf-export-preset/1");
    assert_eq!(out["preset"], "longform");
    let files = out["files"].as_array().unwrap();
    let statuses: Vec<(&str, &str)> = files
        .iter()
        .map(|f| (f["format"].as_str().unwrap(), f["status"].as_str().unwrap()))
        .collect();
    assert!(statuses.contains(&("md", "ok")), "{statuses:?}");
    assert!(statuses.iter().any(|(f, s)| *f == "json" && *s == "ok"));
    assert!(statuses.iter().any(|(f, s)| *f == "zip" && *s == "ok"));
    let platform: Vec<&str> = out["platform"]
        .as_array()
        .unwrap()
        .iter()
        .map(|v| v.as_str().unwrap())
        .collect();
    assert!(platform.contains(&"pdf"));
    let manifest = out["manifest"].as_str().unwrap();
    let path = std::path::Path::new(manifest);
    assert!(path.is_file(), "manifest 必须落盘：{manifest}");
    let parsed: serde_json::Value =
        serde_json::from_str(&std::fs::read_to_string(path).unwrap()).unwrap();
    assert_eq!(parsed["schema"], "nf-export-preset/1");
    assert!(dir.join("result.md").is_file());
    assert!(dir.join("result.json").is_file());
}

#[test]
fn export_preset_unknown_is_usage_error() {
    let draft = draft_from("正文。\n");
    let dir = tmpdir("export-preset-bad");
    run_err(
        "export-preset",
        &json!({"draft": draft, "preset": "novel", "out_dir": pstr(&dir)}),
        2,
        "NF-E-003",
    );
}

#[test]
fn export_preset_report_and_course_platform_sets() {
    let draft = draft_from("正文。\n");
    for (preset, want) in [("report", "html"), ("course", "epub")] {
        let dir = tmpdir(&format!("export-{preset}"));
        let out = run_ok(
            "export-preset",
            &json!({"draft": draft, "preset": preset, "out_dir": pstr(&dir)}),
        );
        let platform: Vec<&str> = out["platform"]
            .as_array()
            .unwrap()
            .iter()
            .map(|v| v.as_str().unwrap())
            .collect();
        assert!(platform.contains(&want), "{preset}: {platform:?}");
    }
}

#[test]
fn quick_assemble_accepts_explicit_slot_inputs() {
    let draft = draft_from("第一段。\n\n第二段。\n");
    let auto = run_ok("quick-assemble", &json!({"draft": draft}));
    let slots: Vec<String> = auto["spec"]["slots"]
        .as_array()
        .unwrap()
        .iter()
        .map(|s| s["id"].as_str().unwrap().to_string())
        .collect();
    assert!(!slots.is_empty());
    let out = run_ok(
        "quick-assemble",
        &json!({"draft": draft, "inputs": {slots[0].clone(): "填槽后的第一段"}}),
    );
    assert!(
        out["markdown"].as_str().unwrap().contains("填槽后的第一段"),
        "{}",
        out["markdown"]
    );
}

#[test]
fn quick_assemble_rejects_unknown_slot_input() {
    let draft = draft_from("正文。\n");
    run_err(
        "quick-assemble",
        &json!({"draft": draft, "inputs": {"SLT-99": "x"}}),
        2,
        "NF-E-003",
    );
}
