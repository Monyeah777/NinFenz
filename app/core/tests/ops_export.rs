//! 导出：md / zip / json（确定性 zip）/ 越界与重名。

#[path = "common/mod.rs"]
mod common;

use common::*;
use nf_app_core::canonical::canonical_bytes;
use nf_app_core::zipsec;
use serde_json::json;

#[test]
fn export_md_writes_file_and_manifest() {
    let out = tmpdir("exp_md");
    let r = run_ok(
        "export",
        &json!({"markdown": "# 标题\n正文\n", "format": "md", "out_dir": pstr(&out), "manifest": true}),
    );
    assert_eq!(r["schema"], "nf-export-manifest/1");
    assert_eq!(r["format"], "md");
    let files = r["files"].as_array().unwrap();
    assert_eq!(files.len(), 1);
    assert_eq!(files[0]["name"], "result.md");
    let bytes = std::fs::read(out.join("result.md")).unwrap();
    assert_eq!(bytes, "# 标题\n正文\n".as_bytes());
    assert_eq!(files[0]["bytes"], bytes.len());
    assert_eq!(
        r["source"]["markdown_digest"],
        nf_app_core::canonical::sha256_hex(&bytes)
    );
    assert_eq!(r["source"]["plan_digest"].as_str().unwrap().len(), 64);
    assert_eq!(
        nf_app_core::schema::validate("nf-export-manifest", &r).len(),
        0
    );
    assert!(out.join("manifest.json").is_file());
    let manifest: serde_json::Value =
        serde_json::from_slice(&std::fs::read(out.join("manifest.json")).unwrap()).unwrap();
    assert_eq!(manifest, r);
}

#[test]
fn export_json_canonicalizes() {
    let out = tmpdir("exp_json");
    let r = run_ok(
        "export",
        &json!({"result": {"markdown": "# t\n", "meta": {"schema": "x", "b": 2, "a": 1}}, "format": "json", "out_dir": pstr(&out)}),
    );
    let bytes = std::fs::read(out.join("result.json")).unwrap();
    let value: serde_json::Value = serde_json::from_slice(&bytes).unwrap();
    assert_eq!(value["meta"]["b"], 2);
    assert_eq!(bytes, canonical_bytes(&value).unwrap());
    assert_eq!(r["files"][0]["name"], "result.json");
    assert_eq!(r["source"]["markdown_digest"].as_str().unwrap().len(), 64);
}

#[test]
fn export_zip_is_deterministic_and_normalized() {
    let out1 = tmpdir("exp_zip1");
    let out2 = tmpdir("exp_zip2");
    let req = json!({"markdown": "# zip\n", "result": {"markdown": "# zip\n", "meta": {"schema": "m", "plan_digest": nf_app_core::fixtures::hex64('a'), "spec_digest": nf_app_core::fixtures::hex64('b')}}, "format": "zip", "out_dir": pstr(&out1)});
    let r1 = run_ok("export", &req);
    let mut req2 = req.clone();
    req2["out_dir"] = json!(pstr(&out2));
    let r2 = run_ok("export", &req2);
    assert_eq!(r1, r2);
    let z1 = std::fs::read(out1.join("result.zip")).unwrap();
    let z2 = std::fs::read(out2.join("result.zip")).unwrap();
    assert_eq!(z1, z2);
    let entries = zipsec::read_zip(&out1.join("result.zip")).unwrap();
    let names: Vec<&str> = entries.iter().map(|e| e.name.as_str()).collect();
    assert_eq!(names, vec!["result.md", "result.meta.json"]);
    let info = zipsec::inspect_zip(&z1).unwrap();
    for (_, mtime, mode, extra) in info {
        assert_eq!(mtime, "1980-01-01T00:00:00");
        assert_eq!(mode.map(|m| m & 0o777), Some(0o644));
        assert!(extra.is_none() || extra.unwrap().is_empty());
    }
    assert_eq!(r1["files"][0]["name"], "result.zip");
    assert_eq!(
        r1["files"][0]["sha256"],
        nf_app_core::canonical::sha256_hex(&z1)
    );
    assert_eq!(
        r1["source"]["plan_digest"],
        nf_app_core::fixtures::hex64('a')
    );
    assert_eq!(
        r1["source"]["spec_digest"],
        nf_app_core::fixtures::hex64('b')
    );
}

#[test]
fn export_zip_duplicate_entry_is_exit1() {
    let out = tmpdir("exp_dup");
    let env = run_err(
        "export",
        &json!({
            "markdown": "# dup\n",
            "format": "zip",
            "out_dir": pstr(&out),
            "files": [{"path": "result.md", "content": "x"}]
        }),
        1,
        "NF-EXP-003",
    );
    assert_eq!(env.result.unwrap()["verdict"], "fail");
}

#[test]
fn export_traversal_is_exit3() {
    let out = tmpdir("exp_trav");
    run_err(
        "export",
        &json!({
            "markdown": "x",
            "format": "zip",
            "out_dir": pstr(&out),
            "files": [{"path": "../escape.txt", "content": "x"}]
        }),
        3,
        "NF-EXP-002",
    );
}

#[test]
fn export_unknown_format_is_exit3() {
    let out = tmpdir("exp_unknown");
    run_err(
        "export",
        &json!({"markdown": "x", "format": "rtf", "out_dir": pstr(&out)}),
        3,
        "NF-E-002",
    );
}

#[test]
fn export_missing_out_dir_is_exit2() {
    run_err(
        "export",
        &json!({"markdown": "x", "format": "md", "out_dir": "Z:/no/such/dir"}),
        2,
        "NF-E-004",
    );
}
#[test]
fn export_source_digests_explicit() {
    let out = tmpdir("exp_src");
    let r = run_ok(
        "export",
        &json!({
            "markdown": "# src\n",
            "format": "md",
            "out_dir": pstr(&out),
            "plan_digest": nf_app_core::fixtures::hex64('c'),
            "spec_digest": nf_app_core::fixtures::hex64('d')
        }),
    );
    assert_eq!(
        r["source"]["plan_digest"],
        nf_app_core::fixtures::hex64('c')
    );
    assert_eq!(
        r["source"]["spec_digest"],
        nf_app_core::fixtures::hex64('d')
    );
    assert_eq!(
        nf_app_core::schema::validate("nf-export-manifest", &r).len(),
        0
    );
}

#[test]
fn export_docx_is_valid_ooxml_and_deterministic() {
    let a = tmpdir("exp_docx_a");
    let b = tmpdir("exp_docx_b");
    let req = |out: &std::path::PathBuf| {
        json!({
            "markdown": "# 标题一\n\n正文**加粗**。\n\n## 小标题\n\n- 列表一\n- 列表二\n",
            "format": "docx",
            "out_dir": pstr(out),
            "title": "演示标题"
        })
    };
    let ra = run_ok("export", &req(&a));
    let rb = run_ok("export", &req(&b));
    assert_eq!(ra["format"], "docx");
    assert_eq!(ra["files"][0]["name"], "result.docx");
    let ba = std::fs::read(a.join("result.docx")).unwrap();
    let bb = std::fs::read(b.join("result.docx")).unwrap();
    assert_eq!(ba, bb, "同输入两次 docx 必须逐字节一致");
    assert_eq!(
        ra["files"][0]["sha256"],
        nf_app_core::canonical::sha256_hex(&ba)
    );
    let entries = nf_app_core::zipsec::read_zip_bytes(&ba).unwrap();
    let names: Vec<&str> = entries.iter().map(|e| e.name.as_str()).collect();
    for need in [
        "[Content_Types].xml",
        "_rels/.rels",
        "word/document.xml",
        "word/styles.xml",
        "docProps/core.xml",
    ] {
        assert!(
            names.contains(&need),
            "docx 缺 entry {need}（实有 {names:?}）"
        );
    }
    let doc = entries
        .iter()
        .find(|e| e.name == "word/document.xml")
        .map(|e| String::from_utf8_lossy(&e.data).to_string())
        .unwrap();
    assert!(doc.contains("Heading1"), "一级标题应用 Heading1 样式");
    assert!(doc.contains("标题一"));
    assert!(doc.contains("• 列表一"), "列表应转为项目符号段落");
    assert_eq!(
        nf_app_core::schema::validate("nf-export-manifest", &ra).len(),
        0
    );
}

#[test]
fn export_docx_reference_styles_are_used() {
    let out = tmpdir("exp_docx_ref");
    let styles = r#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="RefNormal"/></w:style></w:styles>"#;
    let r = run_ok(
        "export",
        &json!({
            "markdown": "# 标题\n\n正文\n",
            "format": "docx",
            "out_dir": pstr(&out),
            "title": "参考样式",
            "docx_styles": styles
        }),
    );
    let bytes = std::fs::read(out.join("result.docx")).unwrap();
    let entries = nf_app_core::zipsec::read_zip_bytes(&bytes).unwrap();
    let actual = entries
        .iter()
        .find(|e| e.name == "word/styles.xml")
        .map(|e| String::from_utf8_lossy(&e.data).to_string())
        .unwrap();
    assert_eq!(actual, styles);
    assert_eq!(
        r["files"][0]["sha256"],
        nf_app_core::canonical::sha256_hex(&bytes)
    );
}

#[test]
fn export_docx_reference_sect_pr_is_used() {
    let out = tmpdir("exp_docx_sect");
    let sect = r#"<w:sectPr><w:pgSz w:w="12240" w:h="15840"/><w:pgMar w:top="720" w:right="720" w:bottom="720" w:left="720" w:header="0" w:footer="0" w:gutter="0"/></w:sectPr>"#;
    run_ok(
        "export",
        &json!({
            "markdown": "# 标题\n",
            "format": "docx",
            "out_dir": pstr(&out),
            "title": "参考页面",
            "docx_sect_pr": sect
        }),
    );
    let bytes = std::fs::read(out.join("result.docx")).unwrap();
    let entries = nf_app_core::zipsec::read_zip_bytes(&bytes).unwrap();
    let doc = entries
        .iter()
        .find(|e| e.name == "word/document.xml")
        .map(|e| String::from_utf8_lossy(&e.data).to_string())
        .unwrap();
    assert!(doc.contains(sect));
}

#[test]
fn export_docx_reference_theme_is_used() {
    let out = tmpdir("exp_docx_theme");
    let theme = r#"<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><a:name val="ref"/></a:theme>"#;
    run_ok(
        "export",
        &json!({
            "markdown": "# 标题\n",
            "format": "docx",
            "out_dir": pstr(&out),
            "title": "参考主题",
            "docx_theme": theme
        }),
    );
    let bytes = std::fs::read(out.join("result.docx")).unwrap();
    let entries = nf_app_core::zipsec::read_zip_bytes(&bytes).unwrap();
    let actual = entries
        .iter()
        .find(|e| e.name == "word/theme/theme1.xml")
        .map(|e| String::from_utf8_lossy(&e.data).to_string())
        .unwrap();
    assert_eq!(actual, theme);
    let rels = entries
        .iter()
        .find(|e| e.name == "word/_rels/document.xml.rels")
        .map(|e| String::from_utf8_lossy(&e.data).to_string())
        .unwrap();
    assert!(rels.contains("theme/theme1.xml"));
}

#[test]
fn export_docx_reference_numbering_is_used() {
    let out = tmpdir("exp_docx_num");
    let numbering = r#"<w:numbering xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:num w:numId="7"><w:abstractNumId w:val="0"/></w:num></w:numbering>"#;
    run_ok(
        "export",
        &json!({
            "markdown": "- 一\n- 二\n",
            "format": "docx",
            "out_dir": pstr(&out),
            "title": "参考编号",
            "docx_numbering": numbering
        }),
    );
    let bytes = std::fs::read(out.join("result.docx")).unwrap();
    let entries = nf_app_core::zipsec::read_zip_bytes(&bytes).unwrap();
    let number_xml = entries
        .iter()
        .find(|e| e.name == "word/numbering.xml")
        .map(|e| String::from_utf8_lossy(&e.data).to_string())
        .unwrap();
    assert_eq!(number_xml, numbering);
    let doc = entries
        .iter()
        .find(|e| e.name == "word/document.xml")
        .map(|e| String::from_utf8_lossy(&e.data).to_string())
        .unwrap();
    assert!(doc.contains("<w:numPr>"));
    assert!(doc.contains("w:numId w:val=\"7\""));
}

#[test]
fn export_docx_strips_header_footer_sect_refs() {
    let out = tmpdir("exp_docx_hdr");
    let sect = r#"<w:sectPr><w:headerReference w:type="default" r:id="rId9"/><w:footerReference w:type="default" r:id="rId10"/><w:pgSz w:w="11906" w:h="16838"/></w:sectPr>"#;
    run_ok(
        "export",
        &json!({
            "markdown": "# 标题\n",
            "format": "docx",
            "out_dir": pstr(&out),
            "title": "页眉清理",
            "docx_sect_pr": sect
        }),
    );
    let bytes = std::fs::read(out.join("result.docx")).unwrap();
    let entries = nf_app_core::zipsec::read_zip_bytes(&bytes).unwrap();
    let doc = entries
        .iter()
        .find(|e| e.name == "word/document.xml")
        .map(|e| String::from_utf8_lossy(&e.data).to_string())
        .unwrap();
    assert!(!doc.contains("headerReference"));
    assert!(!doc.contains("footerReference"));
    assert!(doc.contains("pgSz"));
}

#[test]
fn export_docx_reference_header_footer_are_used() {
    let out = tmpdir("exp_docx_hf");
    let header = r#"<w:hdr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:p><w:r><w:t>页眉</w:t></w:r></w:p></w:hdr>"#;
    let footer = r#"<w:ftr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:p><w:r><w:t>页脚</w:t></w:r></w:p></w:ftr>"#;
    run_ok(
        "export",
        &json!({
            "markdown": "# 标题\n",
            "format": "docx",
            "out_dir": pstr(&out),
            "title": "页眉页脚",
            "docx_header": header,
            "docx_footer": footer
        }),
    );
    let bytes = std::fs::read(out.join("result.docx")).unwrap();
    let entries = nf_app_core::zipsec::read_zip_bytes(&bytes).unwrap();
    let doc = entries
        .iter()
        .find(|e| e.name == "word/document.xml")
        .map(|e| String::from_utf8_lossy(&e.data).to_string())
        .unwrap();
    assert!(doc.contains("rId100"));
    assert!(doc.contains("rId101"));
    assert_eq!(
        entries
            .iter()
            .find(|e| e.name == "word/header1.xml")
            .map(|e| String::from_utf8_lossy(&e.data).to_string())
            .unwrap(),
        header
    );
    assert_eq!(
        entries
            .iter()
            .find(|e| e.name == "word/footer1.xml")
            .map(|e| String::from_utf8_lossy(&e.data).to_string())
            .unwrap(),
        footer
    );
}

#[test]
fn export_docx_renders_markdown_table() {
    let out = tmpdir("exp_docx_table");
    run_ok(
        "export",
        &json!({
            "markdown": "| 列A | 列B |\n|---|---|\n| 1 | 2 |\n",
            "format": "docx",
            "out_dir": pstr(&out),
            "title": "表格"
        }),
    );
    let bytes = std::fs::read(out.join("result.docx")).unwrap();
    let entries = nf_app_core::zipsec::read_zip_bytes(&bytes).unwrap();
    let doc = entries
        .iter()
        .find(|e| e.name == "word/document.xml")
        .map(|e| String::from_utf8_lossy(&e.data).to_string())
        .unwrap();
    assert!(doc.contains("<w:tbl>"));
    assert!(doc.contains("<w:tblBorders>"));
    assert!(doc.contains("<w:tblGrid>"));
    assert!(doc.contains("<w:gridCol"));
    assert!(doc.contains("<w:tblHeader/>"));
    assert!(doc.contains("<w:b/>"));
    assert!(doc.contains("列A"));
    assert!(doc.contains("列B"));
}

#[test]
fn export_docx_renders_quote_and_rule() {
    let out = tmpdir("exp_docx_quote");
    run_ok(
        "export",
        &json!({
            "markdown": "> 引用\n\n---\n",
            "format": "docx",
            "out_dir": pstr(&out),
            "title": "引用"
        }),
    );
    let bytes = std::fs::read(out.join("result.docx")).unwrap();
    let entries = nf_app_core::zipsec::read_zip_bytes(&bytes).unwrap();
    let doc = entries
        .iter()
        .find(|e| e.name == "word/document.xml")
        .map(|e| String::from_utf8_lossy(&e.data).to_string())
        .unwrap();
    assert!(doc.contains("w:pStyle w:val=\"Quote\""));
    assert!(doc.contains("<w:pBdr>"));
}

#[test]
fn export_docx_renders_inline_emphasis() {
    let out = tmpdir("exp_docx_emph");
    run_ok(
        "export",
        &json!({
            "markdown": "普通 **粗体** *斜体* \u{0060}代码\u{0060}\n",
            "format": "docx",
            "out_dir": pstr(&out),
            "title": "强调"
        }),
    );
    let bytes = std::fs::read(out.join("result.docx")).unwrap();
    let entries = nf_app_core::zipsec::read_zip_bytes(&bytes).unwrap();
    let doc = entries
        .iter()
        .find(|e| e.name == "word/document.xml")
        .map(|e| String::from_utf8_lossy(&e.data).to_string())
        .unwrap();
    assert!(doc.contains("<w:b/>"));
    assert!(doc.contains("<w:i/>"));
    assert!(doc.contains("Consolas"));
}

#[test]
fn export_docx_code_block_has_shading() {
    let out = tmpdir("exp_docx_code");
    run_ok(
        "export",
        &json!({
            "markdown": "~~~\ncode\n~~~\n",
            "format": "docx",
            "out_dir": pstr(&out),
            "title": "代码"
        }),
    );
    let bytes = std::fs::read(out.join("result.docx")).unwrap();
    let entries = nf_app_core::zipsec::read_zip_bytes(&bytes).unwrap();
    let doc = entries
        .iter()
        .find(|e| e.name == "word/document.xml")
        .map(|e| String::from_utf8_lossy(&e.data).to_string())
        .unwrap();
    assert!(doc.contains("w:shd"));
    assert!(doc.contains("F5F5F5"));
}

#[test]
fn export_docx_renders_nested_emphasis() {
    let out = tmpdir("exp_docx_nested");
    run_ok(
        "export",
        &json!({
            "markdown": "**粗 *斜***\n",
            "format": "docx",
            "out_dir": pstr(&out),
            "title": "嵌套"
        }),
    );
    let bytes = std::fs::read(out.join("result.docx")).unwrap();
    let entries = nf_app_core::zipsec::read_zip_bytes(&bytes).unwrap();
    let doc = entries
        .iter()
        .find(|e| e.name == "word/document.xml")
        .map(|e| String::from_utf8_lossy(&e.data).to_string())
        .unwrap();
    assert!(doc.contains("<w:b/>"));
    assert!(doc.contains("<w:i/>"));
}

#[test]
fn export_skill_pack_contains_scaffold() {
    let out = tmpdir("exp_skill");
    let r = run_ok(
        "export",
        &json!({
            "markdown": "# 产物\n正文\n",
            "format": "skill",
            "out_dir": pstr(&out),
            "title": "演示技能",
            "project_id": "demo-project",
            "manifest": true
        }),
    );
    assert_eq!(r["format"], "skill");
    assert_eq!(r["files"][0]["name"], "result.skill.zip");
    let bytes = std::fs::read(out.join("result.skill.zip")).unwrap();
    assert_eq!(
        r["files"][0]["sha256"],
        nf_app_core::canonical::sha256_hex(&bytes)
    );
    let entries = nf_app_core::zipsec::read_zip_bytes(&bytes).unwrap();
    let names: Vec<&str> = entries.iter().map(|e| e.name.as_str()).collect();
    for need in ["SKILL.md", "mcp.json", "README.md", "result.md"] {
        assert!(
            names.contains(&need),
            "skill 包缺 entry {need}（实有 {names:?}）"
        );
    }
    let mcp: serde_json::Value = serde_json::from_slice(
        &entries
            .iter()
            .find(|e| e.name == "mcp.json")
            .map(|e| e.data.clone())
            .unwrap(),
    )
    .unwrap();
    assert_eq!(mcp["schema"], "nf-mcp-scaffold/1");
    assert_eq!(mcp["server"]["transport"], "stdio");
    assert_eq!(
        mcp["provenance"]["markdown_digest"],
        r["source"]["markdown_digest"]
    );
    assert_eq!(
        nf_app_core::schema::validate("nf-export-manifest", &r).len(),
        0
    );
    assert!(out.join("manifest.json").is_file());
}

#[test]
fn export_pdf_writes_deterministic_text_pdf() {
    let out = tmpdir("exp_pdf");
    let req = json!({"markdown": "# 标题\n\n正文\n", "format": "pdf", "out_dir": pstr(&out), "title": "标题"});
    let r = run_ok("export", &req);
    assert_eq!(r["format"], "pdf");
    assert_eq!(r["files"][0]["name"], "result.pdf");
    let bytes = std::fs::read(out.join("result.pdf")).unwrap();
    assert!(bytes.starts_with(b"%PDF-1.4"));
    assert!(bytes.ends_with(b"%%EOF\n"));
    let text = String::from_utf8_lossy(&bytes);
    assert!(text.contains("/Type /Page"));
    assert!(text.contains("/STSong-Light"));
    assert!(text.contains("/UniGB-UCS2-H"));
    assert!(text.contains("/Title <68079898>"));
    let out2 = tmpdir("exp_pdf2");
    let mut req2 = req.clone();
    req2["out_dir"] = json!(pstr(&out2));
    run_ok("export", &req2);
    assert_eq!(bytes, std::fs::read(out2.join("result.pdf")).unwrap());
}

#[test]
fn export_manifest_derives_digests_from_plan_and_spec() {
    let out = tmpdir("exp_digest_sources");
    let plan = json!({
        "schema": "nf-assembly-plan/1",
        "pipeline": {"id": "pipeline-demo", "version": "1.0.0", "digest": nf_app_core::fixtures::hex64('a')},
        "steps": [],
        "slots": [],
        "output": {"form": "md"}
    });
    let spec = json!({
        "schema": "nf-md-spec/1",
        "id": "spec-demo",
        "title": "题目",
        "version": "1.0.0",
        "heading_level": 2,
        "sections": [],
        "slots": []
    });
    let r = run_ok(
        "export",
        &json!({
            "markdown": "# 标题
正文
",
            "format": "md",
            "out_dir": pstr(&out),
            "manifest": true,
            "plan": plan,
            "spec": spec
        }),
    );
    assert_eq!(
        r["source"]["plan_digest"],
        nf_app_core::canonical::digest_value(&plan).unwrap()
    );
    assert_eq!(
        r["source"]["spec_digest"],
        nf_app_core::canonical::digest_value(&spec).unwrap()
    );
    assert_ne!(
        r["source"]["spec_digest"].as_str().unwrap(),
        nf_app_core::canonical::sha256_hex(b"")
    );
}

#[test]
fn export_html_and_epub_from_markdown() {
    let out = tmpdir("exp_html");
    let r = run_ok(
        "export",
        &json!({"markdown": "# 标题\n\n正文段落\n", "format": "html", "out_dir": pstr(&out), "title": "示例"}),
    );
    assert_eq!(r["format"], "html");
    assert_eq!(r["files"][0]["name"], "result.html");
    let html = std::fs::read_to_string(out.join("result.html")).unwrap();
    assert!(html.contains("<h1"));
    assert!(html.contains("正文段落"));
    assert_eq!(nf_app_core::schema::validate("nf-export-manifest", &r).len(), 0);

    let out_epub = tmpdir("exp_epub");
    let req = json!({"markdown": "# 标题\n\n正文段落\n", "format": "epub", "out_dir": pstr(&out_epub), "title": "示例"});
    let r2 = run_ok("export", &req);
    assert_eq!(r2["files"][0]["name"], "result.epub");
    let entries = zipsec::read_zip(&out_epub.join("result.epub")).unwrap();
    let names: Vec<&str> = entries.iter().map(|e| e.name.as_str()).collect();
    assert_eq!(names.first().copied(), Some("mimetype"));
    assert!(names.contains(&"OEBPS/content.opf"));
    assert!(names.contains(&"OEBPS/chapter.xhtml"));
    let chapter = entries
        .iter()
        .find(|e| e.name == "OEBPS/chapter.xhtml")
        .map(|e| String::from_utf8_lossy(&e.data).to_string())
        .unwrap();
    assert!(chapter.contains("正文段落"));

    // 确定性：同输入两遍逐字节一致（created_at 固定，EPUB id 由 SDIR digest 派生）。
    let out_epub2 = tmpdir("exp_epub2");
    let mut req2 = req.clone();
    req2["out_dir"] = json!(pstr(&out_epub2));
    run_ok("export", &req2);
    assert_eq!(
        std::fs::read(out_epub.join("result.epub")).unwrap(),
        std::fs::read(out_epub2.join("result.epub")).unwrap()
    );
}
