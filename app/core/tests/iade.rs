use nf_app_core::ops::dispatch;
use serde_json::{json, Value};
use std::fs;
use std::io::Write;
use std::sync::atomic::{AtomicU64, Ordering};

static SEQ: AtomicU64 = AtomicU64::new(0);

fn home() -> String {
    let n = SEQ.fetch_add(1, Ordering::SeqCst);
    let path = std::path::PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("target")
        .join("iade-tests")
        .join(format!("{}-{}", std::process::id(), n));
    let _ = fs::remove_dir_all(&path);
    fs::create_dir_all(&path).unwrap();
    path.to_string_lossy().to_string()
}

fn ok(op: &str, req: Value) -> Value {
    let env = dispatch(op, &req);
    assert!(env.ok, "{op} failed: {:?}", env.error);
    env.result.unwrap()
}

#[test]
fn import_open_annotate_search_and_update() {
    let home = home();
    let imported = ok("iade-import-text", json!({
        "home": home,
        "name": "brief.md",
        "text": "# Q3\n\nRevenue was 100.\n\nQ1 out of scope.",
        "created_at": "2026-01-01T00:00:00Z"
    }));
    let doc_id = imported["document"]["id"].as_str().unwrap().to_string();
    assert_eq!(imported["blocks"].as_array().unwrap().len(), 3);

    let opened = ok("iade-open", json!({"home": home, "document_id": doc_id}));
    assert_eq!(opened["blocks"].as_array().unwrap().len(), 3);
    let block_id = opened["blocks"][1]["id"].as_str().unwrap().to_string();

    let annotated = ok("iade-annotate", json!({
        "home": home,
        "document_id": doc_id,
        "block_id": block_id,
        "text": "Q3 must match metrics.csv",
        "created_at": "2026-01-01T00:00:00Z"
    }));
    assert_eq!(annotated["annotation"]["status"], "candidate");
    let aid = annotated["annotation"]["id"].as_str().unwrap().to_string();
    let updated_annotation = ok("iade-update-annotation", json!({
        "home": home, "id": aid, "text": "Q3 must be exact",
        "created_at": "2026-01-01T00:00:00Z"
    }));
    assert_eq!(updated_annotation["annotation"]["text"], "Q3 must be exact");

    let hits = ok("iade-search", json!({"home": home, "query": "revenue"}));
    assert_eq!(hits["hits"].as_array().unwrap().len(), 1);

    let updated = ok("iade-update-block", json!({
        "home": home,
        "document_id": doc_id,
        "block_id": block_id,
        "text": "Revenue was 150.",
        "created_at": "2026-01-01T00:00:00Z"
    }));
    assert_eq!(updated["blocks"][1]["text"], "Revenue was 150.");
}

#[test]
fn imports_html_and_docx() {
    let home = home();
    let root = std::path::PathBuf::from(&home);
    let html = root.join("a.html");
    fs::write(&html, "<h1>Title</h1><p>Hello <b>world</b></p>").unwrap();
    let imported = ok("iade-import-file", json!({
        "home": home,
        "path": html.to_string_lossy(),
        "name": "a.html",
        "created_at": "2026-01-01T00:00:00Z"
    }));
    assert_eq!(imported["blocks"].as_array().unwrap().len(), 2);

    let docx = root.join("a.docx");
    let bytes = nf_app_core::docx::build_docx("# Docx title

Body text", "a").unwrap();
    fs::write(&docx, bytes).unwrap();
    let imported = ok("iade-import-file", json!({
        "home": home,
        "path": docx.to_string_lossy(),
        "name": "a.docx",
        "created_at": "2026-01-01T00:00:00Z"
    }));
    let blocks = imported["blocks"].as_array().unwrap();
    assert!(blocks.iter().any(|b| b["text"].as_str().unwrap_or("").contains("Docx title")));
}

#[test]
fn backup_and_restore_replaces_workspace() {
    let home = home();
    ok("iade-import-text", json!({
        "home": home, "name": "one.md", "text": "# One

body",
        "created_at": "2026-01-01T00:00:00Z"
    }));
    let archive = std::path::PathBuf::from(&home).join("backup.zip");
    let backup = ok("iade-backup", json!({
        "home": home, "out_path": archive.to_string_lossy(),
        "created_at": "2026-01-01T00:00:00Z"
    }));
    assert!(!backup["tree"].as_str().unwrap().is_empty());

    ok("iade-import-text", json!({
        "home": home, "name": "two.md", "text": "# Two

body",
        "created_at": "2026-01-01T00:00:00Z"
    }));
    let before = ok("iade-list", json!({"home": home}));
    assert_eq!(before["documents"].as_array().unwrap().len(), 2);

    let restored = ok("iade-restore", json!({
        "home": home, "archive": archive.to_string_lossy(), "confirm": true
    }));
    assert_eq!(restored["restored"], true);
    let after = ok("iade-list", json!({"home": home}));
    assert_eq!(after["documents"].as_array().unwrap().len(), 1);
}

#[test]
fn imports_compressed_pdf_text() {
    let home = home();
    let root = std::path::PathBuf::from(&home);
    let content = b"BT /F1 12 Tf 72 720 Td (Hello PDF) Tj ET";
    let mut encoder = flate2::write::ZlibEncoder::new(Vec::new(), flate2::Compression::default());
    encoder.write_all(content).unwrap();
    let compressed = encoder.finish().unwrap();
    let mut pdf = format!("%PDF-1.4
1 0 obj
<< /Length {} /Filter /FlateDecode >>
stream
", compressed.len()).into_bytes();
    pdf.extend_from_slice(&compressed);
    pdf.extend_from_slice(b"
endstream
endobj
%%EOF
");
    let path = root.join("a.pdf");
    fs::write(&path, pdf).unwrap();
    let imported = ok("iade-import-file", json!({
        "home": home, "path": path.to_string_lossy(), "name": "a.pdf",
        "created_at": "2026-01-01T00:00:00Z"
    }));
    let blocks = imported["blocks"].as_array().unwrap();
    assert!(blocks.iter().any(|b| b["text"].as_str().unwrap_or("").contains("Hello PDF")));
}

#[test]
fn imports_folder_top_level_files() {
    let home = home();
    let dir = std::path::PathBuf::from(&home).join("inbox");
    fs::create_dir_all(&dir).unwrap();
    fs::write(dir.join("a.md"), "# A

body").unwrap();
    fs::write(dir.join("b.html"), "<p>Hello</p>").unwrap();
    fs::write(dir.join("skip.png"), b"png").unwrap();
    let result = ok("iade-import-folder", json!({
        "home": home, "dir": dir.to_string_lossy(),
        "created_at": "2026-01-01T00:00:00Z"
    }));
    assert_eq!(result["imported"], 2);
    assert_eq!(result["skipped"], 1);
}

#[test]
fn exports_signed_catalog() {
    let home = home();
    let imported = ok("iade-import-text", json!({
        "home": home, "name": "catalog.md", "text": "# Catalog

body",
        "created_at": "2026-01-01T00:00:00Z"
    }));
    let doc_id = imported["document"]["id"].as_str().unwrap().to_string();
    let assets = std::path::PathBuf::from(&home).join("assets");
    let asset = ok("iade-asset-create", json!({
        "home": home, "document_id": doc_id, "out_dir": assets.to_string_lossy(),
        "created_at": "2026-01-01T00:00:00Z"
    }));
    let catalog_path = std::path::PathBuf::from(&home).join("catalog.json");
    let catalog = ok("iade-catalog-export", json!({
        "home": home, "out_path": catalog_path.to_string_lossy(),
        "created_at": "2026-01-01T00:00:00Z"
    }));
    assert_eq!(catalog["assets"], 1);
    let raw: Value = serde_json::from_slice(&fs::read(&catalog_path).unwrap()).unwrap();
    assert_eq!(raw["schema"], "nf-iade-catalog/1");
    assert!(raw["signature"].as_str().unwrap().len() > 20);
    let verified = ok("iade-catalog-verify", json!({
        "home": home, "catalog_path": catalog_path.to_string_lossy()
    }));
    assert_eq!(verified["assets"], 1);

    let canonical = std::path::PathBuf::from(asset["canonical"].as_str().unwrap());
    fs::write(canonical.parent().unwrap().join("content.md"), "tampered").unwrap();
    let after = ok("iade-catalog-export", json!({
        "home": home, "out_path": catalog_path.to_string_lossy(),
        "created_at": "2026-01-01T00:00:01Z"
    }));
    assert_eq!(after["assets"], 0);
    assert_eq!(after["skipped"], 1);

    let mut tampered = raw.clone();
    tampered["assets"][0]["title"] = json!("tampered");
    fs::write(&catalog_path, serde_json::to_vec_pretty(&tampered).unwrap()).unwrap();
    let response = nf_app_core::ops::dispatch("iade-catalog-verify", &json!({
        "home": home, "catalog_path": catalog_path.to_string_lossy()
    }));
    assert!(!response.ok);
    assert_eq!(response.error.as_ref().unwrap()["code"], "NF-IADE-009");
}

#[test]
fn imports_folder_recursively_when_requested() {
    let home = home();
    let dir = std::path::PathBuf::from(&home).join("inbox");
    let nested = dir.join("nested");
    fs::create_dir_all(&nested).unwrap();
    fs::write(nested.join("deep.md"), "# Deep

body").unwrap();
    let shallow = ok("iade-import-folder", json!({
        "home": home, "dir": dir.to_string_lossy(),
        "created_at": "2026-01-01T00:00:00Z"
    }));
    assert_eq!(shallow["imported"], 0);
    let deep = ok("iade-import-folder", json!({
        "home": home, "dir": dir.to_string_lossy(), "recursive": true,
        "created_at": "2026-01-01T00:00:00Z"
    }));
    assert_eq!(deep["imported"], 1);
}

#[test]
fn stats_reflects_workspace() {
    let home = home();
    let imported = ok("iade-import-text", json!({
        "home": home, "name": "stats.md", "text": "# Stats

body",
        "created_at": "2026-01-01T00:00:00Z"
    }));
    let doc_id = imported["document"]["id"].as_str().unwrap().to_string();
    let block_id = imported["blocks"][1]["id"].as_str().unwrap().to_string();
    let annotated = ok("iade-annotate", json!({
        "home": home, "document_id": doc_id, "block_id": block_id,
        "text": "note", "created_at": "2026-01-01T00:00:00Z"
    }));
    let aid = annotated["annotation"]["id"].as_str().unwrap().to_string();
    ok("iade-review-annotation", json!({
        "home": home, "id": aid, "decision": "accept",
        "created_at": "2026-01-01T00:00:00Z"
    }));
    let stats = ok("iade-stats", json!({"home": home}));
    assert_eq!(stats["documents"], 1);
    assert_eq!(stats["blocks"], 2);
    assert_eq!(stats["annotations"], 1);
    assert_eq!(stats["accepted"], 1);
    assert_eq!(stats["candidates"], 0);
}

#[test]
fn search_paginates_hits() {
    let home = home();
    ok("iade-import-text", json!({
        "home": home, "name": "search.md",
        "text": "x one

x two

x three",
        "created_at": "2026-01-01T00:00:00Z"
    }));
    let page = ok("iade-search", json!({
        "home": home, "query": "x", "limit": 1, "offset": 1
    }));
    assert_eq!(page["total"], 3);
    assert_eq!(page["hits"].as_array().unwrap().len(), 1);
    assert_eq!(page["limit"], 1);
    assert_eq!(page["offset"], 1);

    // 越界页：offset 超过命中总数时给空页、total 仍是真实总数（原生「下一页」靠这个判末页）
    let beyond = ok("iade-search", json!({
        "home": home, "query": "x", "limit": 50, "offset": 10
    }));
    assert_eq!(beyond["total"], 3);
    assert_eq!(beyond["hits"].as_array().unwrap().len(), 0);
    assert_eq!(beyond["offset"], 10);
}

#[test]
fn recursive_folder_has_depth_limit() {
    let home = home();
    let mut dir = std::path::PathBuf::from(&home).join("deep");
    for i in 0..10 {
        dir = dir.join(format!("d{i}"));
    }
    fs::create_dir_all(&dir).unwrap();
    fs::write(dir.join("too-deep.md"), "# Deep

body").unwrap();
    let result = ok("iade-import-folder", json!({
        "home": home, "dir": std::path::PathBuf::from(&home).join("deep").to_string_lossy(),
        "recursive": true, "created_at": "2026-01-01T00:00:00Z"
    }));
    assert_eq!(result["imported"], 0);
    assert!(result["skipped"].as_u64().unwrap() > 0);
}

#[test]
fn repairs_missing_block_cache() {
    let home = home();
    let imported = ok("iade-import-text", json!({
        "home": home, "name": "repair.md", "text": "# Repair

body",
        "created_at": "2026-01-01T00:00:00Z"
    }));
    let doc_id = imported["document"]["id"].as_str().unwrap().to_string();
    let blocks = std::path::PathBuf::from(&home).join("iade").join("blocks").join(format!("{doc_id}.json"));
    fs::remove_file(&blocks).unwrap();
    let repaired = ok("iade-repair", json!({
        "home": home, "created_at": "2026-01-01T00:00:00Z"
    }));
    assert_eq!(repaired["rebuilt_blocks"], 1);
    let opened = ok("iade-open", json!({"home": home, "document_id": doc_id}));
    assert_eq!(opened["blocks"].as_array().unwrap().len(), 2);
}

#[test]
fn deletes_document_and_dependents() {
    let home = home();
    let imported = ok("iade-import-text", json!({
        "home": home, "name": "delete.md", "text": "# Delete

body",
        "created_at": "2026-01-01T00:00:00Z"
    }));
    let doc_id = imported["document"]["id"].as_str().unwrap().to_string();
    let block_id = imported["blocks"][1]["id"].as_str().unwrap().to_string();
    ok("iade-annotate", json!({
        "home": home, "document_id": doc_id, "block_id": block_id,
        "text": "note", "created_at": "2026-01-01T00:00:00Z"
    }));
    let deleted = ok("iade-delete-document", json!({
        "home": home, "document_id": doc_id,
        "created_at": "2026-01-01T00:00:00Z"
    }));
    assert_eq!(deleted["deleted"], doc_id);
    let listed = ok("iade-list", json!({"home": home}));
    assert_eq!(listed["documents"].as_array().unwrap().len(), 0);
    assert_eq!(listed["annotations"].as_array().unwrap().len(), 0);
    let opened = nf_app_core::ops::dispatch("iade-open", &json!({"home": home, "document_id": doc_id}));
    assert!(!opened.ok);
}

#[test]
fn review_annotation_accept_and_reject() {
    let home = home();
    let imported = ok("iade-import-text", json!({
        "home": home, "name": "review.md", "text": "# R

body",
        "created_at": "2026-01-01T00:00:00Z"
    }));
    let doc_id = imported["document"]["id"].as_str().unwrap().to_string();
    let block_id = imported["blocks"][1]["id"].as_str().unwrap().to_string();
    let annotated = ok("iade-annotate", json!({
        "home": home, "document_id": doc_id, "block_id": block_id,
        "text": "candidate", "created_at": "2026-01-01T00:00:00Z"
    }));
    let aid = annotated["annotation"]["id"].as_str().unwrap().to_string();
    let accepted = ok("iade-review-annotation", json!({
        "home": home, "id": aid, "decision": "accept",
        "created_at": "2026-01-01T00:00:00Z"
    }));
    assert_eq!(accepted["annotation"]["review_status"], "accepted");
    let opened = ok("iade-open", json!({"home": home, "document_id": doc_id}));
    assert_eq!(opened["annotations"][0]["review_status"], "accepted");
    let rejected = ok("iade-review-annotation", json!({
        "home": home, "id": aid, "decision": "reject",
        "created_at": "2026-01-01T00:00:00Z"
    }));
    assert_eq!(rejected["annotation"]["review_status"], "rejected");
}

#[test]
fn imports_ccos_result_candidates() {
    let home = home();
    let imported = ok("iade-import-text", json!({
        "home": home, "name": "ccos-result.md", "text": "# R

body",
        "created_at": "2026-01-01T00:00:00Z"
    }));
    let doc_id = imported["document"]["id"].as_str().unwrap().to_string();
    let block_id = imported["blocks"][1]["id"].as_str().unwrap().to_string();
    let out = std::path::PathBuf::from(&home).join("ccos-out");
    let task = ok("iade-ccos-task", json!({
        "home": home, "document_id": doc_id, "out_dir": out.to_string_lossy(),
        "created_at": "2026-01-01T00:00:00Z"
    }));
    let task_id = task["task"]["id"].as_str().unwrap().to_string();
    let task_digest = task["task"]["task_digest"].as_str().unwrap().to_string();
    let result = json!({
        "schema": "nf-iade-ccos-result/1",
        "task_id": task_id,
        "document_id": doc_id,
        "status": "succeeded",
        "candidates": [{"block_id": block_id, "kind": "evidence", "text": "candidate from ccos", "confidence": 90}],
        "human_review": false,
        "task_digest": task_digest
    });
    let result_path = std::path::PathBuf::from(&home).join("result.json");
    fs::write(&result_path, serde_json::to_vec_pretty(&result).unwrap()).unwrap();
    let imported_result = ok("iade-ccos-import-result", json!({
        "home": home, "path": result_path.to_string_lossy()
    }));
    assert_eq!(imported_result["imported"], 1);
    let opened = ok("iade-open", json!({"home": home, "document_id": doc_id}));
    assert_eq!(opened["annotations"].as_array().unwrap().len(), 1);
}

#[test]
fn creates_ccos_handoff_task() {
    let home = home();
    let imported = ok("iade-import-text", json!({
        "home": home, "name": "ccos.md", "text": "# Ccos

body",
        "created_at": "2026-01-01T00:00:00Z"
    }));
    let doc_id = imported["document"]["id"].as_str().unwrap().to_string();
    let out = std::path::PathBuf::from(&home).join("ccos-out");
    let created = ok("iade-ccos-task", json!({
        "home": home, "document_id": doc_id, "out_dir": out.to_string_lossy(),
        "created_at": "2026-01-01T00:00:00Z"
    }));
    assert_eq!(created["task"]["schema"], "nf-iade-ccos-task/1");
    assert_eq!(created["task"]["constraints"]["selected_blocks"], 2);
    assert!(std::path::Path::new(created["path"].as_str().unwrap()).is_file());
}

#[test]
fn signed_asset_create_verify_and_tamper_rejected() {
    let home = home();
    let imported = ok("iade-import-text", json!({
        "home": home, "name": "asset.md", "text": "# Asset

body",
        "created_at": "2026-01-01T00:00:00Z"
    }));
    let doc_id = imported["document"]["id"].as_str().unwrap().to_string();
    let out = std::path::PathBuf::from(&home).join("assets");
    let created = ok("iade-asset-create", json!({
        "home": home, "document_id": doc_id, "out_dir": out.to_string_lossy(),
        "created_at": "2026-01-01T00:00:00Z"
    }));
    let manifest = std::path::PathBuf::from(created["path"].as_str().unwrap());
    let verified = ok("iade-asset-verify", json!({
        "home": home, "manifest_path": manifest.to_string_lossy()
    }));
    assert_eq!(verified["verified"], true);

    let content = manifest.parent().unwrap().join("content.md");
    fs::write(&content, "tampered").unwrap();
    let response = nf_app_core::ops::dispatch("iade-asset-verify", &json!({
        "home": home, "manifest_path": manifest.to_string_lossy()
    }));
    assert!(!response.ok);
    assert_eq!(response.error.as_ref().unwrap()["code"], "NF-IADE-008");
}

#[cfg(windows)]
#[test]
fn ocr_adapter_reads_text_via_env_command() {
    let home = home();
    let dir = std::path::PathBuf::from(&home);
    let bat = dir.join("fake-ocr.bat");
    fs::write(&bat, "@echo off\r\necho OCR TEXT FROM IMAGE\r\n").unwrap();
    let img = dir.join("scan.png");
    fs::write(&img, b"not-a-real-png").unwrap();
    let previous = std::env::var("NF_APP_OCR_CMD").ok();
    std::env::set_var("NF_APP_OCR_CMD", bat.to_string_lossy().to_string());
    let result = ok(
        "iade-import-file",
        json!({"home": home, "path": img.to_string_lossy(), "created_at": "2026-01-01T00:00:00Z"}),
    );
    match previous {
        Some(value) => std::env::set_var("NF_APP_OCR_CMD", value),
        None => std::env::remove_var("NF_APP_OCR_CMD"),
    }
    assert!(result["document"]["name"].as_str().unwrap().ends_with("scan.png"));
    let blocks = result["blocks"].as_array().unwrap();
    assert!(blocks
        .iter()
        .any(|b| b["text"].as_str().unwrap_or("").contains("OCR TEXT")));
}

#[test]
fn exports_annotations_csv() {
    let home = home();
    let imported = ok("iade-import-text", json!({
        "home": home, "name": "csv.md", "text": "# A

body",
        "created_at": "2026-01-01T00:00:00Z"
    }));
    let doc_id = imported["document"]["id"].as_str().unwrap().to_string();
    let block_id = imported["blocks"][1]["id"].as_str().unwrap().to_string();
    ok("iade-annotate", json!({
        "home": home, "document_id": doc_id, "block_id": block_id,
        "text": "a,b \"quoted\"", "created_at": "2026-01-01T00:00:00Z"
    }));
    let out = std::path::PathBuf::from(&home).join("annotations.csv");
    let exported = ok("iade-export-annotations", json!({
        "home": home, "out_path": out.to_string_lossy()
    }));
    assert_eq!(exported["annotations"], 1);
    let csv = fs::read_to_string(out).unwrap();
    assert!(csv.contains("\"a,b \"\"quoted\"\"\""));
}

#[test]
fn receipt_create_verify_and_tamper_rejected() {
    let home = home();
    let subject = "a".repeat(64);
    let created = ok("iade-receipt-create", json!({
        "home": home, "subject_digest": subject,
        "operation": "iade.document.export", "actor": "local",
        "created_at": "2026-01-01T00:00:00Z"
    }));
    let receipt = created["receipt"].clone();
    let verified = ok("iade-receipt-verify", json!({"home": home, "receipt": receipt}));
    assert_eq!(verified["verified"], true);

    let mut tampered = created["receipt"].clone();
    tampered["actor"] = json!("other");
    let response = nf_app_core::ops::dispatch("iade-receipt-verify", &json!({"home": home, "receipt": tampered}));
    assert!(!response.ok);
    assert_eq!(response.error.as_ref().unwrap()["code"], "NF-IADE-007");
}

#[test]
fn receipt_verify_without_keys_does_not_create_them() {
    let home = home();
    let key_dir = std::path::PathBuf::from(&home).join("iade").join("keys");
    assert!(!key_dir.exists(), "test home 应为空");
    let subject = "b".repeat(64);
    let payload = nf_app_core::canonical::sha256_hex(
        format!("{subject}\niade.document.export\nlocal").as_bytes(),
    );
    let signature = format!("{}==", "A".repeat(86));
    let receipt = json!({
        "schema": "nf-iade-receipt/1",
        "id": "r_test",
        "subject_digest": subject,
        "operation": "iade.document.export",
        "actor": "local",
        "created_at": "2026-01-01T00:00:00Z",
        "payload_digest": payload,
        "signature": signature
    });
    let response = dispatch("iade-receipt-verify", &json!({"home": home, "receipt": receipt}));
    assert!(!response.ok);
    assert_eq!(response.error.as_ref().unwrap()["code"], "NF-IADE-007");
    assert!(!key_dir.exists(), "验签不应创建密钥");
}

#[test]
fn receipt_embeds_signing_key_and_survives_key_rotation() {
    let home = home();
    let subject = "c".repeat(64);
    let created = ok("iade-receipt-create", json!({
        "home": home, "subject_digest": subject,
        "operation": "iade.document.export", "actor": "local",
        "created_at": "2026-01-01T00:00:00Z"
    }));
    let receipt = created["receipt"].clone();
    let public_key = receipt["public_key"].as_str().unwrap();
    assert_eq!(receipt["key_fingerprint"].as_str().unwrap().len(), 64);
    assert!(!public_key.is_empty());

    // 模拟换钥/换机：本机再无当前钥匙，历史回执仍凭自带公钥验签通过且不生成钥匙。
    let key_dir = std::path::PathBuf::from(&home).join("iade").join("keys");
    fs::remove_dir_all(&key_dir).unwrap();
    let verified = ok("iade-receipt-verify", json!({"home": home, "receipt": receipt.clone()}));
    assert_eq!(verified["verified"], true);
    assert!(!key_dir.exists(), "自带公钥验签不应生成密钥");

    // 公钥/指纹被改则拒绝。
    let mut bad_key = receipt.clone();
    let other = ok("iade-receipt-create", json!({
        "home": home, "subject_digest": subject,
        "operation": "iade.document.export", "actor": "local",
        "created_at": "2026-01-01T00:00:00Z"
    }));
    bad_key["public_key"] = other["receipt"]["public_key"].clone();
    let response = dispatch("iade-receipt-verify", &json!({"home": home, "receipt": bad_key}));
    assert!(!response.ok);
    assert_eq!(response.error.as_ref().unwrap()["code"], "NF-IADE-007");

    let mut bad_fp = receipt;
    bad_fp["key_fingerprint"] = json!("0".repeat(64));
    let response = dispatch("iade-receipt-verify", &json!({"home": home, "receipt": bad_fp}));
    assert!(!response.ok);
    assert_eq!(response.error.as_ref().unwrap()["code"], "NF-IADE-007");
}

#[test]
fn asset_verify_rejects_path_escape() {
    let home = home();
    let dir = std::path::PathBuf::from(&home).join("bad-asset");
    fs::create_dir_all(&dir).unwrap();
    let outside = std::path::PathBuf::from(&home).join("secret.txt");
    fs::write(&outside, "x").unwrap();
    let manifest = json!({
        "schema": "nf-iade-asset/1",
        "id": "as_bad",
        "files": [{"path": "../secret.txt", "digest": "00"}],
        "signature": "AAAA"
    });
    let manifest_path = dir.join("manifest.json");
    fs::write(&manifest_path, serde_json::to_vec(&manifest).unwrap()).unwrap();
    let response = dispatch("iade-asset-verify", &json!({
        "home": home, "manifest_path": manifest_path.to_string_lossy()
    }));
    assert!(!response.ok);
    assert_eq!(response.error.as_ref().unwrap()["code"], "NF-IADE-008");
}

#[test]
fn sync_conflict_skip_then_overwrite() {
    let source = home();
    let imported = ok("iade-import-text", json!({
        "home": source, "name": "remote.md", "text": "# Remote

remote body",
        "created_at": "2026-01-01T00:00:00Z"
    }));
    let doc_id = imported["document"]["id"].as_str().unwrap().to_string();
    let bundle = std::path::PathBuf::from(&source).join("sync.json");
    ok("iade-sync-export", json!({
        "home": source, "out_path": bundle.to_string_lossy(),
        "created_at": "2026-01-01T00:00:00Z"
    }));

    let target = home();
    ok("iade-import-text", json!({
        "home": target, "id": doc_id, "name": "local.md", "text": "# Local

local body",
        "created_at": "2026-01-01T00:00:00Z"
    }));
    let skipped = ok("iade-sync-import", json!({
        "home": target, "path": bundle.to_string_lossy(),
        "created_at": "2026-01-01T00:00:00Z"
    }));
    assert_eq!(skipped["overwritten"], 0);
    assert_eq!(skipped["conflicts"].as_array().unwrap().len(), 1);
    let opened = ok("iade-open", json!({"home": target, "document_id": doc_id}));
    assert!(opened["blocks"][1]["text"].as_str().unwrap().contains("local"));

    let overwritten = ok("iade-sync-import", json!({
        "home": target, "path": bundle.to_string_lossy(), "conflict": "overwrite",
        "created_at": "2026-01-01T00:00:00Z"
    }));
    assert_eq!(overwritten["overwritten"], 1);
    let opened = ok("iade-open", json!({"home": target, "document_id": doc_id}));
    assert!(opened["blocks"][1]["text"].as_str().unwrap().contains("remote"));
}

#[test]
fn sync_export_import_merges_into_empty_home() {
    let source = home();
    let imported = ok("iade-import-text", json!({
        "home": source, "name": "sync.md", "text": "# Sync

body",
        "created_at": "2026-01-01T00:00:00Z"
    }));
    let doc_id = imported["document"]["id"].as_str().unwrap().to_string();
    let block_id = imported["blocks"][1]["id"].as_str().unwrap().to_string();
    ok("iade-annotate", json!({
        "home": source, "document_id": doc_id, "block_id": block_id,
        "text": "sync annotation", "created_at": "2026-01-01T00:00:00Z"
    }));
    let bundle = std::path::PathBuf::from(&source).join("sync.json");
    let exported = ok("iade-sync-export", json!({
        "home": source, "out_path": bundle.to_string_lossy(),
        "created_at": "2026-01-01T00:00:00Z"
    }));
    assert_eq!(exported["documents"], 1);

    let target = home();
    let result = ok("iade-sync-import", json!({
        "home": target, "path": bundle.to_string_lossy(),
        "created_at": "2026-01-01T00:00:00Z"
    }));
    assert_eq!(result["imported"], 1);
    assert_eq!(result["conflicts"].as_array().unwrap().len(), 0);
    let listed = ok("iade-list", json!({"home": target}));
    assert_eq!(listed["documents"].as_array().unwrap().len(), 1);
    assert_eq!(listed["annotations"].as_array().unwrap().len(), 1);
}

#[test]
fn list_and_delete_annotation() {
    let home = home();
    let imported = ok("iade-import-text", json!({
        "home": home,
        "name": "a.md",
        "text": "# A\n\nbody",
        "created_at": "2026-01-01T00:00:00Z"
    }));
    let doc_id = imported["document"]["id"].as_str().unwrap().to_string();
    let block_id = imported["blocks"][1]["id"].as_str().unwrap().to_string();
    let annotated = ok("iade-annotate", json!({
        "home": home,
        "document_id": doc_id,
        "block_id": block_id,
        "text": "note",
        "created_at": "2026-01-01T00:00:00Z"
    }));
    let aid = annotated["annotation"]["id"].as_str().unwrap().to_string();
    let listed = ok("iade-list", json!({"home": home}));
    assert_eq!(listed["documents"].as_array().unwrap().len(), 1);
    assert_eq!(listed["annotations"].as_array().unwrap().len(), 1);
    ok("iade-delete-annotation", json!({"home": home, "id": aid}));
    let after = ok("iade-list", json!({"home": home}));
    assert_eq!(after["annotations"].as_array().unwrap().len(), 0);
}

#[test]
fn workbench_graph_projects_docs_blocks_modules_and_optional_evidence() {
    let home = home();
    let imported = ok("iade-import-text", json!({
        "home": home,
        "name": "graph.md",
        "text": "# Graph\n\nRevenue was 100.",
        "created_at": "2026-01-01T00:00:00Z"
    }));
    let doc_id = imported["document"]["id"].as_str().unwrap().to_string();
    let opened = ok("iade-open", json!({"home": home, "document_id": doc_id}));
    let block_id = opened["blocks"][1]["id"].as_str().unwrap().to_string();
    ok("iade-annotate", json!({
        "home": home,
        "document_id": doc_id,
        "block_id": block_id,
        "text": "evidence claim",
        "created_at": "2026-01-01T00:00:00Z"
    }));
    let claim = ok("iade-claim-create", json!({
        "home": home,
        "document_id": doc_id,
        "block_id": block_id,
        "text": "Revenue was 100.",
        "created_at": "2026-01-01T00:00:00Z"
    }));
    assert_eq!(claim["claim"]["schema"], "nf-iade-claim/1");
    assert!(claim["claim"]["span"].is_array(), "claim 应记录 block 内字符区间");
    assert!(claim["claim"]["sentence"].as_str().unwrap_or("").contains("Revenue was 100."));
    let claims = ok("iade-claim-list", json!({"home": home, "document_id": doc_id}));
    assert_eq!(claims["claims"].as_array().unwrap().len(), 1);

    let module = json!({
        "schema": "nf-module/1",
        "id": "mod-brief",
        "version": "1.0.0",
        "title": "简报体",
        "kind": "section",
        "accepts": {"pipelines": ["*"], "assets": ["report"]},
        "emits": {"blocks": ["section", "paragraph"]},
        "template": "# {{SLT-01}}"
    });
    let without = ok("workbench-graph", json!({
        "home": home, "modules": [module.clone()], "include_evidence": false,
        "artifacts": [{"id": "result-md", "type": "artifact", "label": "result.md", "digest": "a".repeat(64), "ref": "result.md"}]
    }));
    let graph = &without["graph"];
    assert_eq!(graph["schema"], "nf-artifact-graph/1");
    assert_eq!(graph["digest"].as_str().unwrap().len(), 64);
    let types: Vec<&str> = graph["nodes"].as_array().unwrap().iter()
        .filter_map(|n| n["type"].as_str()).collect();
    assert!(types.contains(&"artifact"));
    assert!(types.contains(&"block"));
    assert!(types.contains(&"module"));
    assert!(types.contains(&"artifact"));
    assert!(!types.contains(&"annotation"));
    assert!(!types.contains(&"claim"));

    let with = ok("workbench-graph", json!({
        "home": home, "modules": [module], "include_evidence": true
    }));
    let types: Vec<&str> = with["graph"]["nodes"].as_array().unwrap().iter()
        .filter_map(|n| n["type"].as_str()).collect();
    assert!(types.contains(&"annotation"));
    assert!(types.contains(&"claim"));
    assert!(with["graph"]["edges"].as_array().unwrap().iter()
        .any(|e| e["kind"] == "annotates"));
    assert!(with["graph"]["edges"].as_array().unwrap().iter()
        .any(|e| e["kind"] == "derived_from"));
}

#[test]
fn unified_graph_has_workspace_detected_modules_assets_and_granularity() {
    let home = home();
    ok("iade-import-text", json!({
        "home": home, "name": "holo.md",
        "text": "# Intro\n\nBody text.\n\n【模块A】\n\n模块正文。",
        "created_at": "2026-01-01T00:00:00Z"
    }));
    let assets = std::path::Path::new(&home).join("iade").join("assets").join("as_demo");
    fs::create_dir_all(&assets).unwrap();
    fs::write(assets.join("manifest.json"), serde_json::to_vec(&json!({
        "schema": "nf-iade-asset/1", "id": "as_demo", "title": "演示资产",
        "digest": "b".repeat(64), "source_ids": []
    })).unwrap()).unwrap();

    let full = ok("workbench-graph", json!({"home": home}));
    let nodes = full["graph"]["nodes"].as_array().unwrap();
    assert!(nodes.iter().any(|n| n["type"] == "workspace"));
    assert!(nodes.iter().any(|n| n["type"] == "asset"));
    let labels: Vec<&str> = nodes.iter().filter(|n| n["type"] == "module")
        .filter_map(|n| n["label"].as_str()).collect();
    assert!(labels.contains(&"Intro"), "labels {labels:?}");
    assert!(labels.contains(&"模块A"), "labels {labels:?}");
    assert_eq!(full["stats"]["assets"], 1);

    let ws = ok("workbench-graph", json!({"home": home, "granularity": "workspace"}));
    assert_eq!(ws["granularity"], "workspace");
    assert!(ws["graph"]["nodes"].as_array().unwrap().iter().all(|n| n["type"] == "workspace"));
    assert_eq!(full["graph"]["digest"], ws["graph"]["digest"], "digest 仍锚全图");

    let evidence = ok("workbench-graph", json!({"home": home, "granularity": "evidence", "include_evidence": true}));
    assert!(evidence["graph"]["nodes"].as_array().unwrap().iter()
        .all(|n| n["type"] == "annotation" || n["type"] == "claim"));
}
