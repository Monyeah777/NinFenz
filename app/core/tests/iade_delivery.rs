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
    eprintln!("document.xml={xml}");
    assert!(
        xml.contains("vertAlign") && xml.contains("参考文献") && xml.contains("[1]"),
        "docx 未保留引用标记/参考文献：{xml}"
    );
    assert!(
        xml.contains("营收增长") && xml.contains("Q3 财报"),
        "docx 缺少正文/来源：{xml}"
    );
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
    assert!(xml.contains("vertAlign") && xml.contains("参考文献"), "{xml}");
    let _ = std::fs::remove_dir_all(&dir);
}
