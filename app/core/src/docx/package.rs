use super::*;
use std::collections::BTreeMap;

/// Markdown → document.xml 的 body 段落序列（确定性）。
pub(crate) fn document_body(markdown: &str, numbered: bool, num_id: &str) -> (String, Vec<(usize, String)>) {
    let mut parts: Vec<String> = Vec::new();
    let mut in_code = false;
    let lines: Vec<&str> = markdown.lines().collect();
    let mut defs: BTreeMap<String, usize> = BTreeMap::new();
    for line in &lines {
        let t = line.trim();
        if let Some(rest) = t.strip_prefix("[^") {
            if let Some((id, _)) = rest.split_once("]:") {
                if !id.is_empty() && !defs.contains_key(id) {
                    let next = defs.len() + 1;
                    defs.insert(id.to_string(), next);
                }
            }
        }
    }
    let mut i = 0usize;
    while i < lines.len() {
        let raw = lines[i];
        i += 1;
        let line = raw.trim_end_matches('\r');
        let trimmed = line.trim();
        if trimmed.starts_with("[^") && trimmed.contains("]:") {
            continue;
        }
        if trimmed.starts_with("~~~") {
            in_code = !in_code;
            continue;
        }
        if in_code {
            parts.push(paragraph_code(
                if line.is_empty() { " " } else { line },
                Some("Code"),
                false,
                num_id,
            ));
            continue;
        }
        if trimmed.is_empty() {
            continue;
        }
        if is_table_row(trimmed) {
            let mut rows: Vec<Vec<String>> = Vec::new();
            let mut j = i - 1;
            while j < lines.len() {
                let t = lines[j].trim();
                if !is_table_row(t) {
                    break;
                }
                let cells = table_cells(t);
                if !is_table_separator(&cells) {
                    rows.push(cells);
                }
                j += 1;
            }
            i = j;
            parts.push(table_xml(&rows));
            continue;
        }
        if trimmed.starts_with('>') {
            parts.push(paragraph(
                &cite_inline(trimmed.trim_start_matches('>').trim(), &defs),
                Some("Quote"),
                false,
                num_id,
            ));
            continue;
        }
        if trimmed.len() >= 3
            && (trimmed.chars().all(|c| c == '-')
                || trimmed.chars().all(|c| c == '*')
                || trimmed.chars().all(|c| c == '_'))
        {
            parts.push(
                "<w:p><w:pPr><w:pBdr><w:bottom w:val=\"single\" w:sz=\"6\" w:space=\"1\" w:color=\"auto\"/></w:pBdr></w:pPr><w:r><w:t> </w:t></w:r></w:p>"
                    .to_string(),
            );
            continue;
        }
        let hashes = trimmed.chars().take_while(|c| *c == '#').count();
        if (1..=6).contains(&hashes) {
            let rest = trimmed[hashes..].trim();
            if !rest.is_empty() {
                parts.push(paragraph(&cite_inline(rest, &defs), Some(heading_style(hashes)), false, num_id));
                continue;
            }
        }
        if let Some(rest) = trimmed
            .strip_prefix("- ")
            .or_else(|| trimmed.strip_prefix("* "))
            .or_else(|| trimmed.strip_prefix("+ "))
        {
            let bullet_text = if numbered {
                rest.to_string()
            } else {
                format!("• {rest}")
            };
            parts.push(paragraph(&cite_inline(&bullet_text, &defs), None, numbered, num_id));
            continue;
        }
        parts.push(paragraph(&cite_inline(trimmed, &defs), None, false, num_id));
    }
    if parts.is_empty() {
        parts.push(paragraph(" ", None, false, num_id));
    }
    let mut notes: Vec<(usize, String)> = defs.iter().filter_map(|(id, n)| {
        lines.iter().find_map(|line| {
            let t = line.trim();
            let rest = t.strip_prefix("[^")?;
            let (found, text) = rest.split_once("]:")?;
            (found == id).then(|| (*n, text.trim().to_string()))
        })
    }).collect();
    notes.sort_by_key(|(n, _)| *n);
    (parts.join(""), notes)
}

pub(crate) const STYLES: &str = r#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/></w:style>
<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/><w:pPr><w:keepNext/><w:spacing w:before="240" w:after="120"/><w:outlineLvl w:val="0"/></w:pPr><w:rPr><w:b/><w:sz w:val="36"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/><w:pPr><w:keepNext/><w:spacing w:before="200" w:after="100"/><w:outlineLvl w:val="1"/></w:pPr><w:rPr><w:b/><w:sz w:val="32"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading3"><w:name w:val="heading 3"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/><w:pPr><w:keepNext/><w:spacing w:before="160" w:after="80"/><w:outlineLvl w:val="2"/></w:pPr><w:rPr><w:b/><w:sz w:val="28"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading4"><w:name w:val="heading 4"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/><w:pPr><w:keepNext/><w:outlineLvl w:val="3"/></w:pPr><w:rPr><w:b/><w:sz w:val="24"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading5"><w:name w:val="heading 5"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/><w:pPr><w:keepNext/><w:outlineLvl w:val="4"/></w:pPr><w:rPr><w:b/><w:sz w:val="22"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading6"><w:name w:val="heading 6"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/><w:pPr><w:keepNext/><w:outlineLvl w:val="5"/></w:pPr><w:rPr><w:b/><w:sz w:val="20"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Code"><w:name w:val="Code"/><w:basedOn w:val="Normal"/><w:rPr><w:rFonts w:ascii="Consolas" w:hAnsi="Consolas" w:eastAsia="Consolas"/><w:sz w:val="20"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Quote"><w:name w:val="Quote"/><w:basedOn w:val="Normal"/><w:qFormat/><w:pPr><w:pBdr><w:left w:val="single" w:sz="6" w:space="4" w:color="auto"/></w:pBdr><w:ind w:left="360"/></w:pPr><w:rPr><w:i/></w:rPr></w:style>
</w:styles>
"#;

pub(crate) const CONTENT_TYPES: &str = r#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>
<Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>
</Types>
"#;

pub(crate) const ROOT_RELS: &str = r#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>
<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/>
</Relationships>
"#;

pub(crate) const DOCUMENT_RELS: &str = r#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>
"#;

pub(crate) const APP_PROPS: &str = r#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties" xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">
<Application>NF APP</Application><AppVersion>1.0</AppVersion>
</Properties>
"#;

pub(crate) fn core_props(title: &str) -> String {
    format!(
        "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>\n<cp:coreProperties xmlns:cp=\"http://schemas.openxmlformats.org/package/2006/metadata/core-properties\" xmlns:dc=\"http://purl.org/dc/elements/1.1/\" xmlns:dcterms=\"http://purl.org/dc/terms/\" xmlns:xsi=\"http://www.w3.org/2001/XMLSchema-instance\">\n<dc:title>{title}</dc:title><dc:creator>NF APP</dc:creator><cp:lastModifiedBy>NF APP</cp:lastModifiedBy>\n<dcterms:created xsi:type=\"dcterms:W3CDTF\">{date}</dcterms:created>\n<dcterms:modified xsi:type=\"dcterms:W3CDTF\">{date}</dcterms:modified>\n</cp:coreProperties>\n",
        title = esc(title),
        date = CORE_DATE
    )
}

pub(crate) const DEFAULT_SECT_PR: &str = r#"<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" w:header="708" w:footer="708" w:gutter="0"/></w:sectPr>"#;

pub(crate) fn document_xml(markdown: &str, sect_pr: &str, numbered: bool, num_id: &str) -> (String, String) {
    let (body, notes) = document_body(markdown, numbered, num_id);
    let document = format!(
        "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>\n<w:document xmlns:w=\"http://schemas.openxmlformats.org/wordprocessingml/2006/main\"><w:body>{}{}</w:body></w:document>\n",
        body, sect_pr
    );
    (document, footnotes_xml(&notes))
}

fn footnotes_xml(notes: &[(usize, String)]) -> String {
    if notes.is_empty() { return String::new(); }
    let mut body = String::from(
        "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>\n<w:footnotes xmlns:w=\"http://schemas.openxmlformats.org/wordprocessingml/2006/main\">\
         <w:footnote w:type=\"separator\" w:id=\"-1\"><w:p><w:r><w:separator/></w:r></w:p></w:footnote>\
         <w:footnote w:type=\"continuationSeparator\" w:id=\"0\"><w:p><w:r><w:continuationSeparator/></w:r></w:p></w:footnote>"
    );
    for (n, text) in notes {
        body.push_str(&format!(
            "<w:footnote w:id=\"{n}\"><w:p><w:r><w:t xml:space=\"preserve\">{}</w:t></w:r></w:p></w:footnote>",
            esc(text)
        ));
    }
    body.push_str("</w:footnotes>\n");
    body
}

/// 生成 .docx 字节（确定性；同 input 同 bytes）。
pub fn build_docx(markdown: &str, title: &str) -> Result<Vec<u8>, CoreError> {
    build_docx_with_styles(markdown, title, None, None, None, None, None, None)
}

/// 参考样式：用调用方提供的 word/styles.xml 替换内置样式（reference-doc 继承）。
pub fn build_docx_with_styles(
    markdown: &str,
    title: &str,
    styles: Option<&str>,
    sect_pr: Option<&str>,
    theme: Option<&str>,
    numbering: Option<&str>,
    header: Option<&str>,
    footer: Option<&str>,
) -> Result<Vec<u8>, CoreError> {
    let styles_xml = styles.unwrap_or(STYLES);
    let sect_xml_raw = sect_pr.unwrap_or(DEFAULT_SECT_PR);
    // 当前只继承页面设置，不继承页眉页脚；移除悬空引用，避免 Word 打开失败。
    let mut sect_xml = Regex::new(r"<w:(header|footer)Reference[^>]*/>")
        .expect("sectPr 清理正则")
        .replace_all(sect_xml_raw, "")
        .to_string();
    if header.is_some() {
        sect_xml = sect_xml.replace(
            "</w:sectPr>",
            "<w:headerReference w:type=\"default\" r:id=\"rId100\"/></w:sectPr>",
        );
    }
    if footer.is_some() {
        sect_xml = sect_xml.replace(
            "</w:sectPr>",
            "<w:footerReference w:type=\"default\" r:id=\"rId101\"/></w:sectPr>",
        );
    }
    let sect_xml = sect_xml.as_str();
    if let Some(t) = theme {
        if t.len() > 1024 * 1024 || !t.contains("<a:theme") {
            return Err(CoreError::new("NF-EXP-002")
                .with_message("docx 参考主题非法（需 a:theme）")
                .with_exit(3));
        }
    }
    if let Some(n) = numbering {
        if n.len() > 1024 * 1024 || !n.contains("<w:numbering") {
            return Err(CoreError::new("NF-EXP-002")
                .with_message("docx 参考编号非法（需 w:numbering）")
                .with_exit(3));
        }
    }
    if let Some(h) = header {
        if h.len() > 1024 * 1024 || !h.contains("<w:hdr") {
            return Err(CoreError::new("NF-EXP-002")
                .with_message("docx 参考页眉非法（需 w:hdr）")
                .with_exit(3));
        }
    }
    if let Some(f) = footer {
        if f.len() > 1024 * 1024 || !f.contains("<w:ftr") {
            return Err(CoreError::new("NF-EXP-002")
                .with_message("docx 参考页脚非法（需 w:ftr）")
                .with_exit(3));
        }
    }
    if sect_xml.len() > 1024 * 1024
        || !sect_xml.contains("<w:sectPr")
        || !sect_xml.contains("</w:sectPr>")
    {
        return Err(CoreError::new("NF-EXP-002")
            .with_message("docx 参考页面设置非法（需 w:sectPr）")
            .with_exit(3));
    }
    if styles_xml.len() > 1024 * 1024 {
        return Err(CoreError::new("NF-EXP-002")
            .with_message("docx 参考样式超过 1 MiB")
            .with_exit(3));
    }
    if !styles_xml.contains("<w:styles") {
        return Err(CoreError::new("NF-EXP-002")
            .with_message("docx 参考样式缺 w:styles 根")
            .with_exit(3));
    }
    let num_id = numbering
        .and_then(|n| {
            Regex::new(r#"w:num[^>]*w:numId="([0-9]+)""#)
                .ok()
                .and_then(|re| re.captures(n))
                .and_then(|c| c.get(1))
                .map(|m| m.as_str().to_string())
        })
        .unwrap_or_else(|| "1".to_string());
    let (document_xml, footnotes_xml) = document_xml(markdown, sect_xml, numbering.is_some(), &num_id);
    let has_footnotes = !footnotes_xml.is_empty();
    let mut content_types = CONTENT_TYPES.to_string();
    let mut document_rels = DOCUMENT_RELS.to_string();
    if numbering.is_some() {
        content_types = content_types.replace(
            "</Types>",
            "<Override PartName=\"/word/numbering.xml\" ContentType=\"application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml\"/></Types>",
        );
        document_rels = document_rels.replace(
            "</Relationships>",
            "<Relationship Id=\"rId3\" Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/numbering\" Target=\"numbering.xml\"/></Relationships>",
        );
    }
    if header.is_some() {
        content_types = content_types.replace(
            "</Types>",
            "<Override PartName=\"/word/header1.xml\" ContentType=\"application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml\"/></Types>",
        );
        document_rels = document_rels.replace(
            "</Relationships>",
            "<Relationship Id=\"rId100\" Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/header\" Target=\"header1.xml\"/></Relationships>",
        );
    }
    if footer.is_some() {
        content_types = content_types.replace(
            "</Types>",
            "<Override PartName=\"/word/footer1.xml\" ContentType=\"application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml\"/></Types>",
        );
        document_rels = document_rels.replace(
            "</Relationships>",
            "<Relationship Id=\"rId101\" Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer\" Target=\"footer1.xml\"/></Relationships>",
        );
    }
    if has_footnotes {
        content_types = content_types.replace(
            "</Types>",
            "<Override PartName=\"/word/footnotes.xml\" ContentType=\"application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml\"/></Types>",
        );
        document_rels = document_rels.replace(
            "</Relationships>",
            "<Relationship Id=\"rId102\" Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/footnotes\" Target=\"footnotes.xml\"/></Relationships>",
        );
    }
    if theme.is_some() {
        content_types = content_types.replace(
            "</Types>",
            "<Override PartName=\"/word/theme/theme1.xml\" ContentType=\"application/vnd.openxmlformats-officedocument.theme+xml\"/></Types>",
        );
        document_rels = document_rels.replace(
            "</Relationships>",
            "<Relationship Id=\"rId2\" Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme\" Target=\"theme/theme1.xml\"/></Relationships>",
        );
    }
    let mut entries: Vec<(String, Vec<u8>)> = vec![
        (
            "[Content_Types].xml".to_string(),
            content_types.into_bytes(),
        ),
        ("_rels/.rels".to_string(), ROOT_RELS.as_bytes().to_vec()),
        (
            "docProps/app.xml".to_string(),
            APP_PROPS.as_bytes().to_vec(),
        ),
        (
            "docProps/core.xml".to_string(),
            core_props(title).into_bytes(),
        ),
        (
            "word/_rels/document.xml.rels".to_string(),
            document_rels.into_bytes(),
        ),
        (
            "word/document.xml".to_string(),
            document_xml.into_bytes(),
        ),
        (
            "word/styles.xml".to_string(),
            styles_xml.as_bytes().to_vec(),
        ),
    ];
    if let Some(n) = numbering {
        entries.push(("word/numbering.xml".to_string(), n.as_bytes().to_vec()));
    }
    if let Some(h) = header {
        entries.push(("word/header1.xml".to_string(), h.as_bytes().to_vec()));
    }
    if let Some(f) = footer {
        entries.push(("word/footer1.xml".to_string(), f.as_bytes().to_vec()));
    }
    if has_footnotes {
        entries.push(("word/footnotes.xml".to_string(), footnotes_xml.into_bytes()));
    }
    if let Some(t) = theme {
        entries.push(("word/theme/theme1.xml".to_string(), t.as_bytes().to_vec()));
    }
    zipsec::zip_bytes(&entries)
}


fn cite_inline(text: &str, defs: &BTreeMap<String, usize>) -> String {
    if defs.is_empty() { return text.to_string(); }
    let mut out = String::new();
    let mut rest = text;
    while let Some(start) = rest.find("[^") {
        let Some(rel_end) = rest[start + 2..].find(']') else { break; };
        let end = start + 2 + rel_end;
        let id = &rest[start + 2..end];
        if let Some(n) = defs.get(id) {
            out.push_str(&rest[..start]);
            out.push('\u{E000}');
            out.push_str(&n.to_string());
            out.push('\u{E001}');
            rest = &rest[end + 1..];
        } else {
            out.push_str(&rest[..=end]);
            rest = &rest[end + 1..];
        }
    }
    out.push_str(rest);
    out
}
