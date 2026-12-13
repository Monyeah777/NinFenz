#[path = "common/mod.rs"]
mod common;

use common::*;
use serde_json::json;
use std::io::Read;

#[test]
fn docx_delivery_preserves_markdown_citations() {
    let dir = tmpdir("iade_docx_citation");
    let markdown = "# 报告\n\n营收增长 10% [^c1]。\n\n[^c1]: Q3 财报，第 4 页。\n";
    let out = run_ok(
        "export",
        &json!({"markdown": markdown, "format": "docx", "out_dir": pstr(&dir), "title": "报告"}),
    );
    let name = out["files"][0]["name"].as_str().unwrap();
    assert_eq!(name, "result.docx");
    let bytes = std::fs::read(dir.join("result.docx")).unwrap();
    let mut archive = zip::ZipArchive::new(std::io::Cursor::new(bytes)).unwrap();
    let mut xml = String::new();
    archive.by_name("word/document.xml").unwrap().read_to_string(&mut xml).unwrap();
    let mut notes = String::new();
    archive.by_name("word/footnotes.xml").unwrap().read_to_string(&mut notes).unwrap();
    let mut types = String::new();
    archive.by_name("[Content_Types].xml").unwrap().read_to_string(&mut types).unwrap();
    let mut rels = String::new();
    archive.by_name("word/_rels/document.xml.rels").unwrap().read_to_string(&mut rels).unwrap();
    assert!(xml.contains("footnoteReference"), "docx 缺 footnoteReference：{xml}");
    assert!(xml.contains("营收增长"), "docx 缺正文：{xml}");
    assert!(notes.contains("Q3 财报"), "footnotes 缺来源：{notes}");
    assert!(types.contains("/word/footnotes.xml"), "缺 footnotes content-type");
    assert!(rels.contains("footnotes.xml"), "缺 footnotes relationship");
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn docx_delivery_from_v2_claim_citations() {
    let dir = tmpdir("iade_docx_v2_citation");
    let draft = run_ok("draft-create", &json!({"title": "报告", "text": "# 报告\n\n营收增长 10%。"}));
    let assembled = run_ok("workbench-assemble-v2", &json!({
        "draft": draft,
        "claims": [{"id":"c1","text":"营收增长 10%。","sentence":"营收增长 10%。"}]
    }));
    let md = assembled["markdown"].as_str().unwrap();
    assert!(md.contains("[^c1]"), "{md}");
    let out = run_ok("export", &json!({"markdown": md, "format": "docx", "out_dir": pstr(&dir), "title": "报告"}));
    let bytes = std::fs::read(dir.join(out["files"][0]["name"].as_str().unwrap())).unwrap();
    let mut archive = zip::ZipArchive::new(std::io::Cursor::new(bytes)).unwrap();
    let mut xml = String::new();
    archive.by_name("word/document.xml").unwrap().read_to_string(&mut xml).unwrap();
    let mut notes = String::new();
    archive.by_name("word/footnotes.xml").unwrap().read_to_string(&mut notes).unwrap();
    assert!(xml.contains("footnoteReference"), "{xml}");
    assert!(notes.contains("营收增长"), "{notes}");
    let _ = std::fs::remove_dir_all(&dir);
}
