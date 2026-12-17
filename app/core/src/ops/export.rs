//! 导出：md / zip / json；docx/pdf 走导出器探测（缺 → NF-EXP-004 exit 4）。
//! zip 确定性：entry 按 path 码点升序、mtime 1980-01-01、权限 0644、无 extra field。

use crate::error::{CoreError, OpOutcome};
use crate::ops::{ensure_out_dir, opt_bool, opt_str, req_str, usage};
use crate::report::failure_report;
use crate::zipsec;
use serde_json::{json, Value};

fn is_hex64(s: &str) -> bool {
    s.len() == 64
        && s.chars()
            .all(|c| c.is_ascii_hexdigit() && !c.is_ascii_uppercase())
}

fn valid_rel_path(p: &str) -> bool {
    crate::fsutil::validate_rel_path(p).is_ok()
}

fn digest_or_empty(v: Option<&Value>) -> Option<String> {
    v.and_then(|x| x.as_str())
        .filter(|s| is_hex64(s))
        .map(|s| s.to_string())
}

/// 来源摘要：请求显式 > 旧 sources[{kind,ref,digest}] > result.meta > 空串摘要占位。
fn resolve_digest(req: &Value, key: &str, kind: &str, result: Option<&Value>) -> String {
    if let Some(d) = digest_or_empty(req.get(key)) {
        return d;
    }
    if let Some(arr) = req.get("sources").and_then(|v| v.as_array()) {
        for s in arr {
            if s.get("kind").and_then(|v| v.as_str()) == Some(kind) {
                if let Some(d) = digest_or_empty(s.get("digest")) {
                    return d;
                }
            }
        }
    }
    if let Some(result) = result {
        if let Some(meta) = result.get("meta") {
            let key_meta = format!("{key}");
            if let Some(d) = digest_or_empty(meta.get(&key_meta)) {
                return d;
            }
        }
    }
    // 请求里带了源对象（plan/spec）时由核心算规范摘要：端壳不必自己算，
    // 也不会再把空摘要（e3b0c4…）写进交付清单。
    if let Some(obj) = req.get(kind) {
        if obj.is_object() {
            if let Ok(d) = crate::canonical::digest_value(obj) {
                return d;
            }
        }
    }
    crate::canonical::sha256_hex(b"")
}

fn markdown_digest_of(req: &Value, result: Option<&Value>, markdown: Option<&str>) -> String {
    if let Some(d) = digest_or_empty(req.get("markdown_digest")) {
        return d;
    }
    if let Some(arr) = req.get("sources").and_then(|v| v.as_array()) {
        for s in arr {
            if s.get("kind").and_then(|v| v.as_str()) == Some("markdown") {
                if let Some(d) = digest_or_empty(s.get("digest")) {
                    return d;
                }
            }
        }
    }
    if let Some(result) = result {
        if let Some(meta) = result.get("meta") {
            if let Some(d) = digest_or_empty(meta.get("markdown_digest")) {
                return d;
            }
        }
    }
    match markdown {
        Some(md) => crate::canonical::sha256_hex(md.as_bytes()),
        None => match result {
            Some(r) => crate::canonical::sha256_hex(
                &crate::canonical::canonical_bytes(r).unwrap_or_default(),
            ),
            None => crate::canonical::sha256_hex(b""),
        },
    }
}

fn export_failure(format: &str, code: &str, path: &str, message: &str) -> Value {
    failure_report(
        "L0",
        &Value::String(format.to_string()),
        "export",
        format,
        code,
        path,
        message,
    )
}

pub fn export(req: &Value) -> OpOutcome {
    let format = req_str(req, "format")?;
    let out_dir = req_str(req, "out_dir")?;
    if !matches!(format, "md" | "zip" | "json" | "docx" | "html" | "epub" | "pdf" | "skill") {
        return Err(CoreError::new("NF-E-002")
            .with_message(format!("未知导出格式 {format}（只支持 md/zip/json/docx/html/epub/pdf/skill）"))
            .with_exit(3));
    }
    let markdown = opt_str(req, "markdown")?;
    let result = match req.get("result") {
        None | Some(Value::Null) => None,
        Some(v @ Value::Object(_)) => Some(v.clone()),
        Some(_) => return Err(usage("请求字段 result 必须是 object")),
    };
    if markdown.is_none() && result.is_none() {
        return Err(usage("请求必须给 markdown 或 result"));
    }
    // V6-27：可选 quantities[]（nf-quantity/1 节点/请求）：校验后写入导出清单；markdown 派生 target 的正文必须包含同一 canonical display。
    let quantities: Vec<Value> = match req.get("quantities") {
        None | Some(Value::Null) => Vec::new(),
        Some(Value::Array(arr)) => {
            let mut out: Vec<Value> = Vec::new();
            for (i, item) in arr.iter().enumerate() {
                let q = crate::quantity::quantity_from_request(&json!({"quantity": item})).map_err(|e| {
                    CoreError::new(&e.code)
                        .with_message(format!("quantities[{i}]: {}", e.message))
                        .at(e.path.unwrap_or_else(|| format!("$.quantities[{i}]")))
                        .with_exit(1)
                })?;
                out.push(q);
            }
            out
        }
        Some(_) => return Err(usage("请求字段 quantities 必须是数组（nf-quantity/1 节点或 quantity 请求对象）")),
    };
    let dir = ensure_out_dir(out_dir)?;

    // 额外文件（可选扩展口，用于 zip）
    let mut extra: Vec<(String, Vec<u8>)> = Vec::new();
    if let Some(arr) = req.get("files") {
        let arr = arr
            .as_array()
            .ok_or_else(|| usage("请求字段 files 必须是数组"))?;
        for (i, f) in arr.iter().enumerate() {
            let p = f
                .get("path")
                .and_then(|v| v.as_str())
                .ok_or_else(|| usage(format!("files[{i}].path 缺失")))?;
            if !valid_rel_path(p) {
                return Err(CoreError::new("NF-EXP-002")
                    .with_message(format!("导出路径越界/不安全：{p}"))
                    .at(format!("$.files[{i}].path"))
                    .with_exit(3));
            }
            let content = f
                .get("content")
                .and_then(|v| v.as_str())
                .ok_or_else(|| usage(format!("files[{i}].content 缺失（只支持文本文件）")))?;
            extra.push((p.to_string(), content.as_bytes().to_vec()));
        }
        extra.sort_by(|a, b| a.0.cmp(&b.0));
        for w in extra.windows(2) {
            if w[0].0 == w[1].0 {
                return Ok((
                    1,
                    export_failure(
                        format,
                        "NF-EXP-003",
                        &format!("$.files.{}", w[0].0),
                        &format!("zip entry 重名：{}", w[0].0),
                    ),
                ));
            }
        }
    }

    let source = json!({
        "plan_digest": resolve_digest(req, "plan_digest", "plan", result.as_ref()),
        "spec_digest": resolve_digest(req, "spec_digest", "spec", result.as_ref()),
        "markdown_digest": markdown_digest_of(req, result.as_ref(), markdown),
    });
    if !quantities.is_empty() && !matches!(format, "json" | "zip" | "skill") {
        let content = markdown.map(str::to_string).or_else(|| {
            result.as_ref().and_then(|r| r.get("markdown")).and_then(|v| v.as_str()).map(str::to_string)
        }).unwrap_or_default();
        for q in &quantities {
            let display = q["display"].as_str().unwrap_or("");
            if !content.contains(display) {
                return Err(CoreError::new("NF-QTY-016")
                    .with_message(format!("导出正文未包含 quantity {} 的 canonical display {display:?}；各 target 必须使用同一 display 串", q["id"].as_str().unwrap_or("")))
                    .at("$.quantities")
                    .with_exit(1));
            }
        }
    }
    let mut files: Vec<Value> = Vec::new();
    match format {
        "md" => {
            let content = markdown
                .map(|s| s.to_string())
                .or_else(|| {
                    result
                        .as_ref()
                        .and_then(|r| r.get("markdown"))
                        .and_then(|v| v.as_str())
                        .map(|s| s.to_string())
                })
                .unwrap_or_default();
            let bytes = content.into_bytes();
            crate::fsutil::write_bytes(&dir.join("result.md"), &bytes)?;
            files.push(json!({
                "name": "result.md",
                "sha256": crate::canonical::sha256_hex(&bytes),
                "bytes": bytes.len() as u64,
            }));
        }
        "json" => {
            let value = match &result {
                Some(r) => r.clone(),
                None => json!({"markdown": markdown.unwrap_or("")}),
            };
            let bytes = crate::canonical::canonical_bytes(&value)?;
            crate::fsutil::write_bytes(&dir.join("result.json"), &bytes)?;
            files.push(json!({
                "name": "result.json",
                "sha256": crate::canonical::sha256_hex(&bytes),
                "bytes": bytes.len() as u64,
            }));
        }
        "zip" => {
            let mut entries: Vec<(String, Vec<u8>)> = Vec::new();
            if let Some(r) = &result {
                if let Some(md) = r.get("markdown").and_then(|v| v.as_str()) {
                    entries.push(("result.md".to_string(), md.as_bytes().to_vec()));
                }
                if let Some(meta) = r.get("meta") {
                    let bytes = crate::canonical::canonical_bytes(meta)?;
                    entries.push(("result.meta.json".to_string(), bytes));
                }
            } else if let Some(md) = markdown {
                entries.push(("result.md".to_string(), md.as_bytes().to_vec()));
            }
            for (p, b) in extra {
                if entries.iter().any(|e| e.0 == p) {
                    return Ok((
                        1,
                        export_failure(
                            format,
                            "NF-EXP-003",
                            &format!("$.files.{p}"),
                            &format!("zip entry 重名：{p}"),
                        ),
                    ));
                }
                entries.push((p, b));
            }
            entries.sort_by(|a, b| a.0.cmp(&b.0));
            let bytes = zipsec::zip_bytes(&entries)?;
            crate::fsutil::write_bytes(&dir.join("result.zip"), &bytes)?;
            files.push(json!({
                "name": "result.zip",
                "sha256": crate::canonical::sha256_hex(&bytes),
                "bytes": bytes.len() as u64,
            }));
        }
        "docx" => {
            let content = markdown
                .map(|s| s.to_string())
                .or_else(|| {
                    result
                        .as_ref()
                        .and_then(|r| r.get("markdown"))
                        .and_then(|v| v.as_str())
                        .map(|s| s.to_string())
                })
                .unwrap_or_default();
            let title = opt_str(req, "title")?.unwrap_or("NF Export");
            let styles = opt_str(req, "docx_styles")?;
            let sect_pr = opt_str(req, "docx_sect_pr")?;
            let theme = opt_str(req, "docx_theme")?;
            let numbering = opt_str(req, "docx_numbering")?;
            let header = opt_str(req, "docx_header")?;
            let footer = opt_str(req, "docx_footer")?;
            let bytes = crate::docx::build_docx_with_styles(
                &content,
                &title,
                styles.as_deref(),
                sect_pr.as_deref(),
                theme.as_deref(),
                numbering.as_deref(),
                header.as_deref(),
                footer.as_deref(),
            )?;
            crate::fsutil::write_bytes(&dir.join("result.docx"), &bytes)?;
            files.push(json!({
                "name": "result.docx",
                "sha256": crate::canonical::sha256_hex(&bytes),
                "bytes": bytes.len() as u64,
            }));
        }
        "pdf" => {
            let content = markdown
                .map(|s| s.to_string())
                .or_else(|| {
                    result
                        .as_ref()
                        .and_then(|r| r.get("markdown"))
                        .and_then(|v| v.as_str())
                        .map(|s| s.to_string())
                })
                .unwrap_or_default();
            if content.trim().is_empty() {
                return Err(usage("pdf 导出需要非空 markdown"));
            }
            let title = opt_str(req, "title")?.unwrap_or("NF Export");
            let bytes = crate::pdf::render_pdf(&content, title)?;
            crate::fsutil::write_bytes(&dir.join("result.pdf"), &bytes)?;
            files.push(json!({
                "name": "result.pdf",
                "sha256": crate::canonical::sha256_hex(&bytes),
                "bytes": bytes.len() as u64,
            }));
        }
        "html" | "epub" => {
            let content = markdown
                .map(|s| s.to_string())
                .or_else(|| {
                    result
                        .as_ref()
                        .and_then(|r| r.get("markdown"))
                        .and_then(|v| v.as_str())
                        .map(|s| s.to_string())
                })
                .unwrap_or_default();
            if content.trim().is_empty() {
                return Err(usage(format!("{format} 导出需要非空 markdown")));
            }
            let title = opt_str(req, "title")?.unwrap_or("NF Export");
            // 固定 created_at：EPUB 的 unique-identifier 由 SDIR digest 派生，必须确定性。
            let created_at = opt_str(req, "created_at")?.unwrap_or("1980-01-01T00:00:00Z");
            let sdir = match crate::sdir::import_op(&json!({
                "markdown": content,
                "title": title,
                "created_at": created_at,
            }))? {
                (0, sdir) => sdir,
                (code, value) => return Ok((code, value)),
            };
            let bytes = crate::build::render_one(&sdir, format, "default")?;
            let name = format!("result.{format}");
            crate::fsutil::write_bytes(&dir.join(&name), &bytes)?;
            files.push(json!({
                "name": name,
                "sha256": crate::canonical::sha256_hex(&bytes),
                "bytes": bytes.len() as u64,
            }));
        }
        "skill" => {
            let md = markdown.or_else(|| {
                result
                    .as_ref()
                    .and_then(|r| r.get("markdown"))
                    .and_then(|v| v.as_str())
            });
            let meta = result.as_ref().and_then(|r| r.get("meta"));
            let project_id = opt_str(req, "project_id")?.unwrap_or("");
            let title = opt_str(req, "title")?.unwrap_or("");
            let bytes = crate::skillpack::build_skill_pack(
                project_id,
                title,
                md,
                meta,
                source["plan_digest"].as_str().unwrap_or(""),
                source["spec_digest"].as_str().unwrap_or(""),
                source["markdown_digest"].as_str().unwrap_or(""),
            )?;
            crate::fsutil::write_bytes(&dir.join("result.skill.zip"), &bytes)?;
            files.push(json!({
                "name": "result.skill.zip",
                "sha256": crate::canonical::sha256_hex(&bytes),
                "bytes": bytes.len() as u64,
            }));
        }
        _ => unreachable!(),
    }

    let mut manifest = json!({
        "schema": "nf-export-manifest/1",
        "format": format,
        "files": files,
        "source": source,
    });
    if !quantities.is_empty() {
        let qsum: Vec<Value> = quantities.iter().map(|q| json!({
            "id": q["id"], "value": q["value"], "unit": q["unit"], "dimension": q["dimension"],
            "precision": q["precision"], "locale": q["locale"], "display": q["display"],
            "value_digest": q["value_digest"], "display_digest": q["display_digest"],
            "format_version": q["format_version"],
        })).collect();
        manifest["quantities"] = Value::Array(qsum);
    }
    let issues = crate::schema::validate("nf-export-manifest", &manifest);
    if !issues.is_empty() {
        return Err(CoreError::new("NF-E-002")
            .with_message(format!(
                "导出清单未通过 nf-export-manifest schema 自检: {}",
                crate::schema::first_issue_text(&issues)
            ))
            .with_exit(3));
    }
    if opt_bool(req, "manifest")? {
        crate::fsutil::write_json_canonical(&dir.join("manifest.json"), &manifest)?;
    }
    Ok((0, manifest))
}
