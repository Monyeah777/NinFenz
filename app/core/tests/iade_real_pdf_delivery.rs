#[path = "common/mod.rs"]
mod common;

use common::*;
use serde_json::json;
use std::io::Read;

/// 可选真实 PDF 交付：IADE_REAL_PDF=/path/to/file.pdf cargo test --test iade_real_pdf_delivery -- --nocapture
#[test]
#[ignore = "requires IADE_REAL_PDF；当前真实 PDF 文本抽取仍有 CMap/Type0 空白"]
fn real_pdf_claims_assemble_and_docx() {
    let Ok(path) = std::env::var("IADE_REAL_PDF") else { return; };
    let home = tmpdir("iade_real_pdf");
    let imported = run_ok("iade-import-file", &json!({"home": pstr(&home), "path": path}));
    let doc_id = imported["document"]["id"].as_str().unwrap().to_string();
    let opened = run_ok("iade-open", &json!({"home": pstr(&home), "document_id": doc_id}));
    let blocks = opened["blocks"].as_array().unwrap();
    let block = blocks.iter()
        .find(|b| b["kind"].as_str() != Some("heading"))
        .unwrap_or(&blocks[0]);
    let block_id = block["id"].as_str().unwrap();
    let text = block["text"].as_str().unwrap();
    let claim = run_ok("iade-claim-create", &json!({
        "home": pstr(&home), "document_id": doc_id, "block_id": block_id, "text": text
    }));
    let draft = run_ok("draft-create", &json!({"title": "真实 PDF", "text": text}));
    assert!(text.chars().count() >= 20, "真实 PDF 提取文本过短：{}", text.chars().count());
    let out = run_ok("workbench-assemble-v2", &json!({
        "draft": draft, "claims": [claim["claim"].clone()]
    }));
    let md = out["markdown"].as_str().unwrap();
    eprintln!("pdf={path} blocks={} chars={} uncited={} md_len={}", blocks.len(), text.chars().count(), out["uncited_claims"], md.len());
    if std::env::var("IADE_PDF_SHOW").is_ok() { eprintln!("text={text}"); }
    let dir = tmpdir("iade_real_pdf_export");
    let export = run_ok("export", &json!({"markdown": md, "format": "docx", "out_dir": pstr(&dir), "title": "真实 PDF"}));
    let bytes = std::fs::read(dir.join(export["files"][0]["name"].as_str().unwrap())).unwrap();
    let mut archive = zip::ZipArchive::new(std::io::Cursor::new(bytes)).unwrap();
    let mut xml = String::new();
    archive.by_name("word/document.xml").unwrap().read_to_string(&mut xml).unwrap();
    let cited = out["uncited_claims"].as_array().map(|a| a.is_empty()).unwrap_or(true);
    if cited {
        let mut notes = String::new();
        archive.by_name("word/footnotes.xml").unwrap().read_to_string(&mut notes).unwrap();
        assert!(xml.contains("footnoteReference"), "{xml}");
        assert!(!notes.trim().is_empty(), "footnotes 为空");
    } else {
        assert!(!xml.trim().is_empty());
    }
    let _ = std::fs::remove_dir_all(&home);
    let _ = std::fs::remove_dir_all(&dir);
}
