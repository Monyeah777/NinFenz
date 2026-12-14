//! 最小确定性 PDF 渲染：文本版式 + 预定义 CJK 字体（STSong-Light / UniGB-UCS2-H）。
//! 不嵌入字体、不渲染图片；中文依赖阅读器的 CJK 预定义字体替换（Acrobat/Edge/Chrome 均支持）。

use crate::error::CoreError;

const PAGE_W: i32 = 595;
const PAGE_H: i32 = 842;
const MARGIN: i32 = 50;
const FONT_SIZE: i32 = 11;
const LEADING: i32 = 15;
const MAX_CHARS: usize = 44;
const MAX_LINES: usize = 48;

fn normalize(markdown: &str) -> Vec<String> {
    let mut lines = Vec::new();
    for raw in markdown.replace("\r\n", "\n").replace('\r', "\n").split('\n') {
        let trimmed = raw.trim_end();
        let head = trimmed.trim_start();
        if head.starts_with("```") {
            continue;
        }
        let mut content = if head.starts_with('#') {
            head.trim_start_matches('#').trim_start().to_string()
        } else {
            trimmed.to_string()
        };
        if let Some(rest) = content.strip_prefix("> ") {
            content = rest.to_string();
        }
        if content.starts_with("- ") || content.starts_with("* ") {
            content = format!("• {}", &content[2..]);
        }
        if content.is_empty() {
            lines.push(String::new());
            continue;
        }
        lines.extend(wrap(&content));
    }
    lines
}

fn wrap(line: &str) -> Vec<String> {
    if line.chars().count() <= MAX_CHARS {
        return vec![line.to_string()];
    }
    let mut chunks = Vec::new();
    let mut current = String::new();
    let mut count = 0usize;
    for c in line.chars() {
        if count >= MAX_CHARS {
            chunks.push(current);
            current = String::new();
            count = 0;
        }
        current.push(c);
        count += 1;
    }
    if !current.is_empty() {
        chunks.push(current);
    }
    chunks
}

fn hex_text(text: &str) -> String {
    let mut out = String::new();
    for unit in text.encode_utf16() {
        out.push_str(&format!("{unit:04X}"));
    }
    out
}

pub fn render_pdf(markdown: &str, title: &str) -> Result<Vec<u8>, CoreError> {
    let lines = normalize(markdown);
    let pages: Vec<Vec<String>> = if lines.is_empty() {
        vec![Vec::new()]
    } else {
        lines.chunks(MAX_LINES).map(|c| c.to_vec()).collect()
    };
    let page_count = pages.len();
    let mut objects: Vec<Vec<u8>> = Vec::new();

    let font_id = 3usize;
    let cid_id = 4usize;
    let descriptor_id = 5usize;
    let page_id = |i: usize| 6 + i;
    let content_id = |i: usize| 6 + page_count + i;

    objects.push(b"<< /Type /Catalog /Pages 2 0 R >>".to_vec());
    let kids: Vec<String> = (0..page_count).map(|i| format!("{} 0 R", page_id(i))).collect();
    objects.push(format!("<< /Type /Pages /Kids [{}] /Count {} >>", kids.join(" "), page_count).into_bytes());
    objects.push(format!("<< /Type /Font /Subtype /Type0 /BaseFont /STSong-Light /Encoding /UniGB-UCS2-H /DescendantFonts [{cid_id} 0 R] >>").into_bytes());
    objects.push(format!("<< /Type /Font /Subtype /CIDFontType0 /BaseFont /STSong-Light /CIDSystemInfo << /Registry (Adobe) /Ordering (GB1) /Supplement 2 >> /FontDescriptor {descriptor_id} 0 R /DW 1000 >>").into_bytes());
    objects.push(b"<< /Type /FontDescriptor /FontName /STSong-Light /Flags 6 /FontBBox [0 -200 1000 900] /ItalicAngle 0 /Ascent 880 /Descent -120 /CapHeight 700 /StemV 80 >>".to_vec());

    for (i, _) in pages.iter().enumerate() {
        objects.push(format!("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_W} {PAGE_H}] /Resources << /Font << /F1 {font_id} 0 R >> >> /Contents {} 0 R >>", content_id(i)).into_bytes());
    }

    for page_lines in &pages {
        let mut stream = String::from("BT\n/F1 ");
        stream.push_str(&FONT_SIZE.to_string());
        stream.push_str(" Tf\n");
        stream.push_str(&format!("{} {} Td\n", MARGIN, PAGE_H - MARGIN));
        stream.push_str(&format!("{LEADING} TL\n"));
        for (idx, line) in page_lines.iter().enumerate() {
            if idx > 0 {
                stream.push_str("T*\n");
            }
            if line.is_empty() {
                continue;
            }
            stream.push_str(&format!("<{}> Tj\n", hex_text(line)));
        }
        stream.push_str("ET");
        let content = stream.into_bytes();
        let mut obj = format!("<< /Length {} >>\nstream\n", content.len()).into_bytes();
        obj.extend_from_slice(&content);
        obj.extend_from_slice(b"\nendstream");
        objects.push(obj);
    }

    let info_id = objects.len() + 1;
    let mut info = format!("<< /Title <{}> /Producer (NF Studio) /CreationDate (D:19800101000000Z) >>", hex_text(title)).into_bytes();
    objects.push(std::mem::take(&mut info));

    let mut out: Vec<u8> = Vec::new();
    out.extend_from_slice(b"%PDF-1.4\n%\xE2\xE3\xCF\xD3\n");
    let mut offsets = Vec::with_capacity(objects.len());
    for (i, obj) in objects.iter().enumerate() {
        offsets.push(out.len());
        out.extend_from_slice(format!("{} 0 obj\n", i + 1).as_bytes());
        out.extend_from_slice(obj);
        out.extend_from_slice(b"\nendobj\n");
    }
    let xref_at = out.len();
    out.extend_from_slice(format!("xref\n0 {}\n", objects.len() + 1).as_bytes());
    out.extend_from_slice(b"0000000000 65535 f \n");
    for offset in &offsets {
        out.extend_from_slice(format!("{offset:010} 00000 n \n").as_bytes());
    }
    out.extend_from_slice(format!("trailer\n<< /Size {} /Root 1 0 R /Info {} 0 R >>\nstartxref\n{xref_at}\n%%EOF\n", objects.len() + 1, info_id).as_bytes());
    Ok(out)
}
