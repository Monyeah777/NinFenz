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
