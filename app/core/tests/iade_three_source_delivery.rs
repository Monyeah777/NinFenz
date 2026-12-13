#[path = "common/mod.rs"]
mod common;

use common::*;
use serde_json::json;
use std::io::Read;

#[test]
fn three_source_claims_assemble_and_docx() {
    let home = tmpdir("iade_three_source");
    let work = tmpdir("iade_three_source_files");
    let pdf = std::path::PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("../fixtures/iade/sample-10p.pdf");
    let md = work.join("q3-notes.md");
    let html = work.join("q3-web.html");
    std::fs::write(&md, "# Q3 notes\n\nRevenue 100; growth 10%.\n").unwrap();
    std::fs::write(&html, "<h1>Q3 web</h1><p>Revenue 100; growth 10%.</p>").unwrap();

    let mut docs = Vec::new();
    for path in [&pdf, &md, &html] {
        let r = run_ok("iade-import-file", &json!({"home": pstr(&home), "path": pstr(path)}));
        let id = r["document"]["id"].as_str().unwrap().to_string();
        let opened = run_ok("iade-open", &json!({"home": pstr(&home), "document_id": id}));
        let block = opened["blocks"].as_array().unwrap().iter()
            .find(|b| b["kind"].as_str() != Some("heading"))
            .cloned()
            .unwrap_or_else(|| opened["blocks"][0].clone());
        let block_id = block["id"].as_str().unwrap().to_string();
        let text = block["text"].as_str().unwrap().to_string();
        let claim = run_ok("iade-claim-create", &json!({
            "home": pstr(&home), "document_id": id, "block_id": block_id, "text": text
        }));
        docs.push((id, text, claim["claim"].clone()));
    }
    assert_eq!(docs.len(), 3);

    let combined = docs.iter().map(|d| d.1.clone()).collect::<Vec<_>>().join("\n\n");
    let draft = run_ok("draft-create", &json!({"title": "三源报告", "text": combined}));
    let claims = docs.iter().map(|d| d.2.clone()).collect::<Vec<_>>();
    let out = run_ok("workbench-assemble-v2", &json!({"draft": draft, "claims": claims}));
    let md_out = out["markdown"].as_str().unwrap();
    assert!(md_out.contains("[^"), "缺少引用标记：{md_out}");
    let uncited = out["uncited_claims"].as_array().map(|a| a.len()).unwrap_or(0);

    let dir = tmpdir("iade_three_source_export");
    let export = run_ok("export", &json!({"markdown": md_out, "format": "docx", "out_dir": pstr(&dir), "title": "三源报告"}));
    let bytes = std::fs::read(dir.join(export["files"][0]["name"].as_str().unwrap())).unwrap();
    let mut archive = zip::ZipArchive::new(std::io::Cursor::new(bytes)).unwrap();
    let mut xml = String::new();
    archive.by_name("word/document.xml").unwrap().read_to_string(&mut xml).unwrap();
    eprintln!("uncited={uncited} md={md_out}\nxml={xml}");
    let mut notes = String::new();
    archive.by_name("word/footnotes.xml").unwrap().read_to_string(&mut notes).unwrap();
    assert!(xml.contains("footnoteReference"), "{xml}");
    assert!(notes.contains("Revenue 100"), "{notes}");
    let _ = std::fs::remove_dir_all(&home);
    let _ = std::fs::remove_dir_all(&work);
    let _ = std::fs::remove_dir_all(&dir);
}
