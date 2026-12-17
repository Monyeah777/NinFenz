//! V6-27 量纲与数值格式（nf-quantity/1）：typed quantity → canonical decimal + UCUM 子集 unit + dimension
//! → 显式 precision/rounding（与 locale 无关）→ 同一 formatter 生成 canonical display → 六 target 只读该 display。
//!
//! - value 必须是字符串形式的十进制（拒绝 JSON number/NaN/Inf/指数）；构造时按声明 precision/rounding 只舍入一次，
//!   node.value 是已量化 canonical decimal，因此 parse(display, locale) 能精确 round-trip value/unit/precision。
//! - unit：UCUM 子集原子（kg/g/mg/ug/m/km/cm/mm/um/nm/s/ms/min/h/d/A/mA/K/Cel/mol/mmol/cd/L/mL/dL/%/1/Hz/N/Pa/J/W/V/Ohm）
//!   + 显式前缀（da,d,k,M,G,m,u,µ,μ,c,n）+ * 乘 / 除 + 整指数；别名→canonical，未知/坏语法 fail closed，不做单位换算。
//! - locale 只在显示层：en-US/de-DE/zh-CN/fr-FR/ja-JP；value_digest 不含 locale/display；display_digest 覆盖 locale/display/format_version。
//! - 六 target md/html/docx/pdf/card/qa 都读取同一节点 display，不在各格式重新 format/round；落盘需 confirm（consent）。
//! - 所有错误 NF-QTY-* 带 path/fix；纯只读、无脚本、无联网、无隐式 fallback。

use crate::canonical::{digest_value, sha256_hex};
use crate::error::{registry as code_registry, CoreError};
use crate::ops::{opt_bool, opt_str, req_str, usage};
use crate::schema::validate;
use serde_json::{json, Map, Value};
use std::fs;
use std::path::PathBuf;

pub const FORMAT_VERSION: &str = "nf-quantity-format/1";
pub const UNITS_VERSION: &str = "nf-quantity-units/1";
pub const NODE_SCHEMA: &str = "nf-quantity";
pub const NODE_VALUE: &str = "nf-quantity/1";
pub const MAX_DECIMALS: u32 = 12;
pub const MAX_SCALE: u32 = 60;
pub const MAX_DIGITS: usize = 60;

pub const ERROR_CODES: [&str; 18] = [
    "NF-QTY-001", "NF-QTY-002", "NF-QTY-003", "NF-QTY-004", "NF-QTY-005", "NF-QTY-006",
    "NF-QTY-007", "NF-QTY-008", "NF-QTY-009", "NF-QTY-010", "NF-QTY-011", "NF-QTY-012",
    "NF-QTY-013", "NF-QTY-014", "NF-QTY-015", "NF-QTY-016", "NF-QTY-017", "NF-QTY-018",
];

const ROUNDINGS: [&str; 4] = ["half_up", "half_even", "half_down", "truncate"];
const TARGETS: [&str; 6] = ["md", "html", "docx", "pdf", "card", "qa"];

fn qerr(code: &str, path: impl Into<String>, message: impl Into<String>) -> CoreError {
    CoreError::new(code).with_message(message).at(path)
}

// ============================================================ decimal (string digit arithmetic, no f64)

#[derive(Clone, Debug, PartialEq, Eq)]
struct Dec {
    neg: bool,
    digits: String, // no leading zeros; "0" for zero
    scale: u32,
}

impl Dec {
    fn zero() -> Self {
        Dec { neg: false, digits: "0".to_string(), scale: 0 }
    }
    fn is_zero(&self) -> bool {
        self.digits == "0"
    }
    fn normalize(mut self) -> Self {
        let trimmed = self.digits.trim_start_matches('0');
        self.digits = if trimmed.is_empty() { "0".to_string() } else { trimmed.to_string() };
        if self.is_zero() {
            return Dec::zero();
        }
        while self.scale > 0 && self.digits.ends_with('0') {
            self.digits.pop();
            self.scale -= 1;
        }
        self
    }
    fn canonical(&self) -> String {
        let mut out = String::new();
        if self.neg && !self.is_zero() {
            out.push('-');
        }
        if self.scale == 0 {
            out.push_str(&self.digits);
        } else {
            let sc = self.scale as usize;
            if self.digits.len() <= sc {
                out.push_str("0.");
                for _ in 0..(sc - self.digits.len()) {
                    out.push('0');
                }
                out.push_str(&self.digits);
            } else {
                let split = self.digits.len() - sc;
                out.push_str(&self.digits[..split]);
                out.push('.');
                out.push_str(&self.digits[split..]);
            }
        }
        out
    }
    fn mul_pow10(&self, k: u32) -> Dec {
        if self.is_zero() {
            return Dec::zero();
        }
        if self.scale >= k {
            Dec { neg: self.neg, digits: self.digits.clone(), scale: self.scale - k }.normalize()
        } else {
            let mut digits = self.digits.clone();
            for _ in 0..(k - self.scale) {
                digits.push('0');
            }
            Dec { neg: self.neg, digits, scale: 0 }.normalize()
        }
    }
}

fn inc_digits(d: &str) -> String {
    let mut bytes: Vec<u8> = d.as_bytes().to_vec();
    let mut i = bytes.len();
    loop {
        if i == 0 {
            bytes.insert(0, b'1');
            break;
        }
        i -= 1;
        if bytes[i] == b'9' {
            bytes[i] = b'0';
        } else {
            bytes[i] += 1;
            break;
        }
    }
    String::from_utf8(bytes).unwrap_or_else(|_| "0".to_string())
}

fn round_dec(d: &Dec, decimals: u32, rounding: &str) -> Dec {
    if d.is_zero() {
        return Dec::zero();
    }
    if d.scale <= decimals {
        return d.clone();
    }
    let drop = (d.scale - decimals) as usize;
    let pad = (drop + 1).saturating_sub(d.digits.len());
    let padded = format!("{}{}", "0".repeat(pad), d.digits);
    let keep_len = padded.len() - drop;
    let kept = &padded[..keep_len];
    let dropped = &padded[keep_len..];
    let db = dropped.as_bytes();
    let first = db[0];
    let rest_nonzero = db[1..].iter().any(|b| *b != b'0');
    let inc = match rounding {
        "truncate" => false,
        "half_up" => first >= b'5',
        "half_down" => first > b'5' || (first == b'5' && rest_nonzero),
        "half_even" => {
            if first > b'5' {
                true
            } else if first < b'5' {
                false
            } else if rest_nonzero {
                true
            } else {
                let last = kept.as_bytes().last().map(|b| b - b'0').unwrap_or(0);
                last % 2 == 1
            }
        }
        _ => false,
    };
    let mut new_digits = kept.to_string();
    if inc {
        new_digits = inc_digits(&new_digits);
    }
    let mut neg = d.neg;
    let trimmed = new_digits.trim_start_matches('0');
    if trimmed.is_empty() {
        neg = false;
    }
    let digits = if trimmed.is_empty() { "0".to_string() } else { trimmed.to_string() };
    Dec { neg, digits, scale: decimals }.normalize()
}

fn parse_decimal_input(raw: &str, path: &str) -> Result<Dec, CoreError> {
    if raw.is_empty() || raw.trim() != raw {
        return Err(qerr("NF-QTY-002", path, format!("value {raw:?} 为空或含首尾空白；必须是规范十进制字符串")));
    }
    let (neg, rest) = match raw.strip_prefix('-') {
        Some(r) => (true, r),
        None => (false, raw),
    };
    if rest.is_empty() || rest.starts_with('+') || rest.starts_with('-') {
        return Err(qerr("NF-QTY-002", path, format!("value {raw:?} 不是规范十进制（不接受 +/重复符号/NaN/Inf/指数）")));
    }
    let mut pieces = rest.split('.');
    let int_part = pieces.next().unwrap_or("");
    let frac_part = pieces.next();
    if pieces.next().is_some() {
        return Err(qerr("NF-QTY-002", path, format!("value {raw:?} 含多个小数点")));
    }
    if int_part.is_empty() || !int_part.bytes().all(|b| b.is_ascii_digit()) {
        return Err(qerr("NF-QTY-002", path, format!("value {raw:?} 含非数字字符（拒绝 NaN/Inf/指数/字母）")));
    }
    let frac = frac_part.unwrap_or("");
    if let Some(f) = frac_part {
        if f.is_empty() || !f.bytes().all(|b| b.is_ascii_digit()) {
            return Err(qerr("NF-QTY-002", path, format!("value {raw:?} 的小数部分非法")));
        }
    }
    if frac.len() > MAX_SCALE as usize {
        return Err(qerr("NF-QTY-003", path, format!("value 小数位 {} 超过上限 {MAX_SCALE}", frac.len())));
    }
    let all = format!("{int_part}{frac}");
    let significant = all.trim_start_matches('0');
    if significant.len() > MAX_DIGITS {
        return Err(qerr("NF-QTY-003", path, format!("value 有效数字 {} 位超过上限 {MAX_DIGITS}", significant.len())));
    }
    let d = Dec {
        neg: neg && !significant.is_empty(),
        digits: if significant.is_empty() { "0".to_string() } else { significant.to_string() },
        scale: frac.len() as u32,
    }
    .normalize();
    Ok(d)
}

// ============================================================ locale table

struct Locale {
    code: &'static str,
    decimal: &'static str,
    group: &'static str,
    percent_space: bool,
    date_pattern: &'static str,
}

const LOCALES: [Locale; 5] = [
    Locale { code: "en-US", decimal: ".", group: ",", percent_space: false, date_pattern: "M/d/yyyy" },
    Locale { code: "de-DE", decimal: ",", group: ".", percent_space: true, date_pattern: "dd.MM.yyyy" },
    Locale { code: "zh-CN", decimal: ".", group: ",", percent_space: false, date_pattern: "yyyy/M/d" },
    Locale { code: "fr-FR", decimal: ",", group: "\u{202f}", percent_space: true, date_pattern: "dd/MM/yyyy" },
    Locale { code: "ja-JP", decimal: ".", group: ",", percent_space: false, date_pattern: "yyyy/MM/dd" },
];

fn get_locale(code: &str) -> Result<&'static Locale, CoreError> {
    LOCALES.iter().find(|l| l.code == code).ok_or_else(|| {
        qerr(
            "NF-QTY-009",
            "$.locale",
            format!("locale {code:?} 未声明；已声明：en-US/de-DE/zh-CN/fr-FR/ja-JP（不静默 fallback）"),
        )
    })
}

fn group_int(int_part: &str, sep: &str) -> String {
    let chars: Vec<char> = int_part.chars().collect();
    if chars.len() <= 3 {
        return int_part.to_string();
    }
    let mut out = String::new();
    for (i, c) in chars.iter().enumerate() {
        if i > 0 && (chars.len() - i) % 3 == 0 {
            out.push_str(sep);
        }
        out.push(*c);
    }
    out
}

fn format_fixed(dec: &Dec, decimals: u32, loc: &Locale) -> String {
    let d = decimals as usize;
    let mut digits = dec.digits.clone();
    let sc = dec.scale as usize;
    if sc < d {
        digits.push_str(&"0".repeat(d - sc));
    }
    let (int_part, frac_part) = if d == 0 {
        (digits.clone(), String::new())
    } else if digits.len() <= d {
        ("0".to_string(), format!("{}{}", "0".repeat(d - digits.len()), digits))
    } else {
        let split = digits.len() - d;
        (digits[..split].to_string(), digits[split..].to_string())
    };
    let grouped = group_int(&int_part, loc.group);
    let mut out = String::new();
    if dec.neg && !dec.is_zero() {
        out.push('-');
    }
    out.push_str(&grouped);
    if d > 0 {
        out.push_str(loc.decimal);
        out.push_str(&frac_part);
    }
    out
}

// ============================================================ UCUM subset units / dimension

#[derive(Clone, Debug)]
struct Atom {
    canonical: String,
    display: String,
    dim: [i8; 7], // mass, length, time, current, temperature, amount, luminous
}

const DIM_NAMES: [&str; 7] = ["mass", "length", "time", "electric_current", "temperature", "amount", "luminous_intensity"];

// (canonical, display, dim, prefixable)
const UNIT_TABLE: [(&str, &str, [i8; 7], bool); 34] = [
    ("kg", "kg", [1, 0, 0, 0, 0, 0, 0], false),
    ("g", "g", [1, 0, 0, 0, 0, 0, 0], true),
    ("mg", "mg", [1, 0, 0, 0, 0, 0, 0], false),
    ("ug", "\u{00b5}g", [1, 0, 0, 0, 0, 0, 0], false),
    ("t", "t", [1, 0, 0, 0, 0, 0, 0], false),
    ("m", "m", [0, 1, 0, 0, 0, 0, 0], true),
    ("km", "km", [0, 1, 0, 0, 0, 0, 0], false),
    ("cm", "cm", [0, 1, 0, 0, 0, 0, 0], false),
    ("mm", "mm", [0, 1, 0, 0, 0, 0, 0], false),
    ("um", "\u{00b5}m", [0, 1, 0, 0, 0, 0, 0], false),
    ("nm", "nm", [0, 1, 0, 0, 0, 0, 0], false),
    ("s", "s", [0, 0, 1, 0, 0, 0, 0], true),
    ("ms", "ms", [0, 0, 1, 0, 0, 0, 0], false),
    ("min", "min", [0, 0, 1, 0, 0, 0, 0], false),
    ("h", "h", [0, 0, 1, 0, 0, 0, 0], false),
    ("d", "d", [0, 0, 1, 0, 0, 0, 0], false),
    ("A", "A", [0, 0, 0, 1, 0, 0, 0], true),
    ("mA", "mA", [0, 0, 0, 1, 0, 0, 0], false),
    ("K", "K", [0, 0, 0, 0, 1, 0, 0], true),
    ("Cel", "\u{00b0}C", [0, 0, 0, 0, 1, 0, 0], false),
    ("mol", "mol", [0, 0, 0, 0, 0, 1, 0], true),
    ("mmol", "mmol", [0, 0, 0, 0, 0, 1, 0], false),
    ("cd", "cd", [0, 0, 0, 0, 0, 0, 1], true),
    ("L", "L", [0, 3, 0, 0, 0, 0, 0], true),
    ("mL", "mL", [0, 3, 0, 0, 0, 0, 0], false),
    ("dL", "dL", [0, 3, 0, 0, 0, 0, 0], false),
    ("%", "%", [0, 0, 0, 0, 0, 0, 0], false),
    ("1", "1", [0, 0, 0, 0, 0, 0, 0], false),
    ("Hz", "Hz", [0, 0, -1, 0, 0, 0, 0], true),
    ("N", "N", [1, 1, -2, 0, 0, 0, 0], true),
    ("Pa", "Pa", [1, -1, -2, 0, 0, 0, 0], true),
    ("J", "J", [1, 2, -2, 0, 0, 0, 0], true),
    ("W", "W", [1, 2, -3, 0, 0, 0, 0], true),
    ("V", "V", [1, 2, -3, -1, 0, 0, 0], true),
];
// Ohm 单列（上表 34 项之外追加）
const OHM: (&str, &str, [i8; 7], bool) = ("Ohm", "\u{03a9}", [1, 2, -3, -2, 0, 0, 0], true);

const ALIASES: [(&str, &str); 26] = [
    ("gram", "g"), ("kilograms", "kg"), ("kilogram", "kg"), ("grams", "g"), ("tonne", "t"),
    ("meter", "m"), ("metre", "m"), ("meters", "m"), ("second", "s"), ("sec", "s"),
    ("minute", "min"), ("hour", "h"), ("hr", "h"), ("day", "d"), ("liter", "L"),
    ("litre", "L"), ("l", "L"), ("celsius", "Cel"), ("degC", "Cel"), ("\u{00b0}C", "Cel"),
    ("C", "Cel"), ("ohm", "Ohm"), ("\u{03a9}", "Ohm"), ("percent", "%"), ("pct", "%"),
    ("\u{00b5}g", "ug"),
];

const PREFIXES: [(&str, &str, &str); 11] = [
    ("da", "da", "da"), ("k", "k", "k"), ("M", "M", "M"), ("G", "G", "G"),
    ("m", "m", "m"), ("u", "u", "\u{00b5}"), ("\u{00b5}", "u", "\u{00b5}"),
    ("\u{03bc}", "u", "\u{00b5}"), ("c", "c", "c"), ("d", "d", "d"), ("n", "n", "n"),
];

fn exact_atom(name: &str) -> Option<Atom> {
    let canon_name = ALIASES.iter().find(|(a, _)| *a == name).map(|(_, c)| *c).unwrap_or(name);
    if canon_name == "Ohm" {
        return Some(Atom { canonical: OHM.0.to_string(), display: OHM.1.to_string(), dim: OHM.2 });
    }
    UNIT_TABLE.iter().find(|(c, _, _, _)| *c == canon_name).map(|(c, d, dim, _)| Atom {
        canonical: c.to_string(),
        display: d.to_string(),
        dim: *dim,
    })
}

fn lookup_atom(name: &str) -> Option<Atom> {
    if name.is_empty() {
        return None;
    }
    if let Some(a) = exact_atom(name) {
        return Some(a);
    }
    for (praw, pcanon, pdisp) in PREFIXES.iter() {
        if let Some(rest) = name.strip_prefix(praw) {
            if rest.is_empty() {
                continue;
            }
            let is_prefixable = if rest == "Ohm" { true } else {
                UNIT_TABLE.iter().any(|(c, _, _, p)| *p && *c == rest)
            };
            if !is_prefixable {
                continue;
            }
            if let Some(a) = exact_atom(rest) {
                return Some(Atom {
                    canonical: format!("{pcanon}{}", a.canonical),
                    display: format!("{pdisp}{}", a.display),
                    dim: a.dim,
                });
            }
        }
    }
    None
}

fn dim_name(d: &[i8; 7]) -> String {
    let named: [(&str, [i8; 7]); 15] = [
        ("dimensionless", [0, 0, 0, 0, 0, 0, 0]),
        ("mass", [1, 0, 0, 0, 0, 0, 0]),
        ("length", [0, 1, 0, 0, 0, 0, 0]),
        ("time", [0, 0, 1, 0, 0, 0, 0]),
        ("electric_current", [0, 0, 0, 1, 0, 0, 0]),
        ("temperature", [0, 0, 0, 0, 1, 0, 0]),
        ("amount", [0, 0, 0, 0, 0, 1, 0]),
        ("luminous_intensity", [0, 0, 0, 0, 0, 0, 1]),
        ("area", [0, 2, 0, 0, 0, 0, 0]),
        ("volume", [0, 3, 0, 0, 0, 0, 0]),
        ("velocity", [0, 1, -1, 0, 0, 0, 0]),
        ("acceleration", [0, 1, -2, 0, 0, 0, 0]),
        ("frequency", [0, 0, -1, 0, 0, 0, 0]),
        ("force", [1, 1, -2, 0, 0, 0, 0]),
        ("pressure", [1, -1, -2, 0, 0, 0, 0]),
    ];
    for (n, v) in named.iter() {
        if v == d {
            return n.to_string();
        }
    }
    if *d == [1, 2, -2, 0, 0, 0, 0] { return "energy".to_string(); }
    if *d == [1, 2, -3, 0, 0, 0, 0] { return "power".to_string(); }
    if *d == [1, 2, -3, -1, 0, 0, 0] { return "electric_potential".to_string(); }
    if *d == [1, 2, -3, -2, 0, 0, 0] { return "electric_resistance".to_string(); }
    let mut parts: Vec<String> = Vec::new();
    for (i, v) in d.iter().enumerate() {
        if *v != 0 {
            parts.push(format!("{}^{}", DIM_NAMES[i], v));
        }
    }
    parts.join("*")
}

#[derive(Clone)]
struct UnitInfo {
    canonical: String,
    display: String,
    dimension: String,
}

fn parse_unit(raw: &str) -> Result<UnitInfo, CoreError> {
    if raw.is_empty() {
        return Err(qerr("NF-QTY-004", "$.unit", "unit 为空；必须给出 UCUM 子集码（如 kg、m/s、%）"));
    }
    if raw.trim() != raw || raw.len() > 64 {
        return Err(qerr("NF-QTY-004", "$.unit", format!("unit {raw:?} 含首尾/内部空白或超长（<=64）")));
    }
    for ch in raw.chars() {
        let ok = ch.is_ascii_alphanumeric() || matches!(ch, '*' | '/' | '.' | '^' | '+' | '-' | '%' | '\u{00b0}' | '\u{00b5}' | '\u{03bc}' | '\u{03a9}');
        if !ok {
            return Err(qerr("NF-QTY-004", "$.unit", format!("unit {raw:?} 含非法字符 {ch:?}（只允许原子、* / . ^ 指数）")));
        }
    }
    let chars: Vec<char> = raw.chars().collect();
    let mut i = 0usize;
    let mut terms: Vec<(Atom, i32)> = Vec::new();
    let mut pending: Option<char> = None;
    let mut expect_term = true;
    while i < chars.len() {
        let c = chars[i];
        if matches!(c, '*' | '/' | '.') {
            if expect_term {
                return Err(qerr("NF-QTY-004", "$.unit", format!("unit {raw:?} 运算符号位置非法（前导/连续运算符）")));
            }
            pending = Some(c);
            expect_term = true;
            i += 1;
            continue;
        }
        if !expect_term {
            return Err(qerr("NF-QTY-004", "$.unit", format!("unit {raw:?} 缺少运算符（只允许 * / . 分隔原子与指数）")));
        }
        let start = i;
        // atom name
        if c == '1' {
            i += 1;
            if i < chars.len() && chars[i].is_ascii_digit() {
                return Err(qerr("NF-QTY-004", "$.unit", format!("unit {raw:?} 中 1 不能带数字后缀（指数请用 1^2）")));
            }
        } else {
            while i < chars.len() {
                let x = chars[i];
                if x.is_ascii_alphabetic() || matches!(x, '%' | '\u{00b0}' | '\u{00b5}' | '\u{03bc}' | '\u{03a9}') {
                    i += 1;
                } else {
                    break;
                }
            }
        }
        if i == start {
            return Err(qerr("NF-QTY-004", "$.unit", format!("unit {raw:?} 在位置 {} 处无法解析单位原子", i)));
        }
        let name: String = chars[start..i].iter().collect();
        // exponent
        let mut exp: i32 = 1;
        let mut has_exp = false;
        if i < chars.len() && chars[i] == '^' {
            i += 1;
            has_exp = true;
        }
        let exp_start = i;
        if i < chars.len() && (chars[i] == '-' || chars[i] == '+') {
            i += 1;
        }
        let digit_start = i;
        while i < chars.len() && chars[i].is_ascii_digit() {
            i += 1;
        }
        if i > digit_start {
            let s: String = chars[if has_exp { exp_start } else { digit_start }..i].iter().collect();
            let parsed: i32 = s.parse().map_err(|_| qerr("NF-QTY-004", "$.unit", format!("unit {raw:?} 指数 {s:?} 非法")))?;
            exp = parsed;
        } else if has_exp {
            return Err(qerr("NF-QTY-004", "$.unit", format!("unit {raw:?} 的 ^ 后缺指数")));
        }
        if exp == 0 || exp.abs() > 9 {
            return Err(qerr("NF-QTY-004", "$.unit", format!("unit {raw:?} 指数 {exp} 超出 1..9 范围（0/超大指数拒）")));
        }
        let atom = lookup_atom(&name).ok_or_else(|| {
            qerr("NF-QTY-005", "$.unit", format!("未知单位 {name:?}（不在 UCUM 子集/前缀规则内；不做猜测，不自动换算）"))
        })?;
        let denom = pending == Some('/');
        let eff = if denom { -exp } else { exp };
        terms.push((atom, eff));
        if terms.len() > 12 {
            return Err(qerr("NF-QTY-004", "$.unit", "unit 复合项超过 12 项上限"));
        }
        pending = None;
        expect_term = false;
    }
    if expect_term || terms.is_empty() {
        return Err(qerr("NF-QTY-004", "$.unit", format!("unit {raw:?} 以运算符结尾或为空表达式")));
    }
    let mut dim = [0i8; 7];
    let mut num: Vec<String> = Vec::new();
    let mut den: Vec<String> = Vec::new();
    let mut num_disp: Vec<String> = Vec::new();
    let mut den_disp: Vec<String> = Vec::new();
    for (atom, eff) in &terms {
        for k in 0..7 {
            dim[k] += atom.dim[k] * (*eff as i8);
        }
        let (cvec, dvec, e) = if *eff > 0 {
            (&mut num, &mut num_disp, *eff)
        } else {
            (&mut den, &mut den_disp, -*eff)
        };
        if e == 1 {
            cvec.push(atom.canonical.clone());
            dvec.push(atom.display.clone());
        } else {
            cvec.push(format!("{}{}", atom.canonical, e));
            dvec.push(format!("{}{}", atom.display, e));
        }
    }
    if num.is_empty() {
        return Err(qerr("NF-QTY-004", "$.unit", format!("unit {raw:?} 没有分子项（不能以 / 开头）")));
    }
    let mut canonical = num.join("*");
    let mut display = num_disp.join("*");
    for d in &den {
        canonical.push('/');
        canonical.push_str(d);
    }
    for d in &den_disp {
        display.push('/');
        display.push_str(d);
    }
    Ok(UnitInfo { canonical, display, dimension: dim_name(&dim) })
}

// ============================================================ precision

struct Prec {
    decimals: u32,
    rounding: String,
    scale: String,
}

fn parse_precision(v: Option<&Value>) -> Result<Prec, CoreError> {
    let obj = match v {
        Some(Value::Object(m)) => m,
        Some(Value::Null) | None => return Err(qerr("NF-QTY-001", "$.precision", "缺少 precision {decimals,rounding,scale}")),
        Some(_) => return Err(qerr("NF-QTY-001", "$.precision", "precision 必须是对象")),
    };
    for k in obj.keys() {
        if !matches!(k.as_str(), "decimals" | "rounding" | "scale") {
            return Err(qerr("NF-QTY-001", format!("$.precision.{k}"), format!("precision 含未知字段 {k:?}")));
        }
    }
    let dv = obj.get("decimals").ok_or_else(|| qerr("NF-QTY-007", "$.precision.decimals", "缺少 precision.decimals"))?;
    let di = match dv {
        Value::Number(n) if n.is_i64() || n.is_u64() => n.as_i64().unwrap_or(-1),
        Value::Number(_) => -1,
        _ => return Err(qerr("NF-QTY-007", "$.precision.decimals", "precision.decimals 必须是整数")),
    };
    if di < 0 || di > MAX_DECIMALS as i64 {
        return Err(qerr("NF-QTY-007", "$.precision.decimals", format!("precision.decimals={di} 非法（必须 0..{MAX_DECIMALS} 整数）")));
    }
    let rounding = obj.get("rounding").and_then(Value::as_str).ok_or_else(|| qerr("NF-QTY-008", "$.precision.rounding", "缺少 precision.rounding 字符串"))?;
    if !ROUNDINGS.contains(&rounding) {
        return Err(qerr("NF-QTY-008", "$.precision.rounding", format!("rounding {rounding:?} 非法（只允许 half_up|half_even|half_down|truncate）")));
    }
    let scale = match obj.get("scale") {
        None | Some(Value::Null) => "decimal".to_string(),
        Some(Value::String(s)) if s == "decimal" || s == "percent" => s.clone(),
        Some(_) => return Err(qerr("NF-QTY-014", "$.precision.scale", "precision.scale 非法（只允许 decimal|percent）")),
    };
    Ok(Prec { decimals: di as u32, rounding: rounding.to_string(), scale })
}

// ============================================================ node construction / digest

fn digest_of(v: &Value, path: &str) -> Result<String, CoreError> {
    digest_value(v).map_err(|e| qerr("NF-QTY-016", path, format!("digest 计算失败：{}", e.message)))
}

pub(crate) fn build_quantity(value_raw: &Value, unit_raw: &Value, precision_raw: Option<&Value>, locale_raw: &Value, expected_dim: Option<&str>) -> Result<Value, CoreError> {
    let raw = match value_raw {
        Value::String(s) => s,
        Value::Number(_) | Value::Bool(_) | Value::Null | Value::Array(_) | Value::Object(_) => {
            return Err(qerr("NF-QTY-018", "$.value", "value 必须是 canonical decimal 字符串（不接受 JSON number/f64/NaN/Inf/布尔/null）"))
        }
    };
    let unit_s = match unit_raw {
        Value::String(s) => s,
        _ => return Err(qerr("NF-QTY-001", "$.unit", "unit 必须是字符串（UCUM 子集码）")),
    };
    let locale_s = match locale_raw {
        Value::String(s) => s,
        _ => return Err(qerr("NF-QTY-009", "$.locale", "locale 必须是字符串并在声明表内")),
    };
    let loc = get_locale(locale_s)?;
    let prec = parse_precision(precision_raw)?;
    let unit = parse_unit(unit_s)?;
    if let Some(ed) = expected_dim {
        if ed != unit.dimension {
            return Err(qerr("NF-QTY-006", "$.dimension", format!("dimension {ed:?} 与 unit {:?} 的量纲 {:?} 不一致", unit.canonical, unit.dimension)));
        }
    }
    if prec.scale == "percent" && unit.canonical != "1" {
        return Err(qerr("NF-QTY-012", "$.precision.scale", format!("scale=percent 只能配无量纲单位 1；unit={:?} 会与百分号重复缩放", unit.canonical)));
    }
    let dec = parse_decimal_input(raw, "$.value")?;
    // 只舍入一次：percent scale 的 canonical value 是分数，量化到 decimals+2 位；display 再 ×100 用 decimals 位。
    let quant_decimals = if prec.scale == "percent" { prec.decimals + 2 } else { prec.decimals };
    let rounded = round_dec(&dec, quant_decimals, &prec.rounding);
    let canonical_value = rounded.canonical();
    let display_num = if prec.scale == "percent" { rounded.mul_pow10(2) } else { rounded.clone() };
    let display = if prec.scale == "percent" {
        format!("{}{}", format_fixed(&display_num, prec.decimals, loc), if loc.percent_space { " %" } else { "%" })
    } else if unit.canonical == "%" {
        format!("{}{}", format_fixed(&rounded, prec.decimals, loc), if loc.percent_space { " %" } else { "%" })
    } else {
        format!("{} {}", format_fixed(&rounded, prec.decimals, loc), unit.display)
    };
    let value_digest = digest_of(
        &json!({
            "schema": "nf-quantity-value/1",
            "value": canonical_value,
            "unit": unit.canonical,
            "dimension": unit.dimension,
            "precision": {"decimals": prec.decimals, "rounding": prec.rounding, "scale": prec.scale},
        }),
        "$.value_digest",
    )?;
    let display_digest = digest_of(
        &json!({
            "schema": "nf-quantity-display/1",
            "locale": locale_s,
            "display": display,
            "format_version": FORMAT_VERSION,
        }),
        "$.display_digest",
    )?;
    let id = format!("qty_{}", &value_digest[..16]);
    let node = json!({
        "schema": NODE_VALUE,
        "id": id,
        "value": canonical_value,
        "unit": unit.canonical,
        "dimension": unit.dimension,
        "precision": {"decimals": prec.decimals, "rounding": prec.rounding, "scale": prec.scale},
        "locale": locale_s,
        "value_digest": value_digest,
        "display": display,
        "display_digest": display_digest,
        "format_version": FORMAT_VERSION,
    });
    if let Some(first) = validate(NODE_SCHEMA, &node).first() {
        return Err(qerr("NF-QTY-001", first.path.clone(), format!("quantity 未过 nf-quantity/1 schema：{}", first.message)));
    }
    Ok(node)
}

pub(crate) fn quantity_from_request(req: &Value) -> Result<Value, CoreError> {
    let q = req.get("quantity");
    if let Some(qv) = q {
        if !qv.is_object() && !qv.is_null() {
            return Err(qerr("NF-QTY-018", "$.quantity", "quantity 必须是对象或省略（顶层给 value/unit/precision/locale）"));
        }
    }
    let source: &Map<String, Value> = match q {
        Some(Value::Object(m)) => m,
        _ => match req.as_object() {
            Some(m) => m,
            None => return Err(qerr("NF-QTY-001", "$", "请求必须是对象")),
        },
    };
    let value_raw = source.get("value").ok_or_else(|| qerr("NF-QTY-001", "$.value", "缺少 value（canonical decimal 字符串）"))?;
    let unit_raw = source.get("unit").ok_or_else(|| qerr("NF-QTY-001", "$.unit", "缺少 unit（UCUM 子集码，必填）"))?;
    let precision_raw = source.get("precision");
    let locale_raw = source.get("locale").ok_or_else(|| qerr("NF-QTY-001", "$.locale", "缺少 locale"))?;
    let expected_dim = match source.get("dimension") {
        None | Some(Value::Null) => None,
        Some(Value::String(s)) => Some(s.as_str()),
        Some(_) => return Err(qerr("NF-QTY-006", "$.dimension", "dimension 必须是字符串（或省略由 core 计算）")),
    };
    let node = build_quantity(value_raw, unit_raw, precision_raw, locale_raw, expected_dim)?;
    // 若请求是完整节点：校验 id/value_digest/display_digest 不可被手改（NF-QTY-016）。
    let is_node = matches!(q, Some(Value::Object(_))) || source.get("schema").and_then(Value::as_str) == Some(NODE_VALUE);
    if is_node {
        if let Some(Value::String(given_disp)) = source.get("display") {
            if node["display"].as_str() != Some(given_disp.as_str()) {
                return Err(qerr("NF-QTY-016", "$.display", format!("display {given_disp:?} 与 canonical 重算结果 {:?} 不一致（篡改/过期/非 canonical）", node["display"].as_str().unwrap_or(""))));
            }
        }
    }
    for (key, path) in [("id", "$.id"), ("value_digest", "$.value_digest"), ("display_digest", "$.display_digest")] {
        if let Some(Value::String(given)) = source.get(key) {
            if node[key].as_str() != Some(given.as_str()) {
                return Err(qerr("NF-QTY-016", path, format!("{key} 与 canonical 重算结果不一致（不接受手改/过期 digest）")));
            }
        }
    }
    Ok(node)
}

// ============================================================ round-trip parse

struct ParsedNum {
    neg: bool,
    digits: String,
    scale: u32,
    decimals: u32,
}

fn parse_localized_number(text: &str, loc: &Locale, path: &str) -> Result<ParsedNum, CoreError> {
    if text.is_empty() || text.trim() != text {
        return Err(qerr("NF-QTY-010", path, format!("数值部分 {text:?} 为空或含首尾空白")));
    }
    let (neg, rest) = match text.strip_prefix('-') {
        Some(r) => (true, r),
        None => (false, text),
    };
    if rest.is_empty() || rest.starts_with('+') || rest.starts_with('-') {
        return Err(qerr("NF-QTY-010", path, format!("数值部分 {text:?} 符号非法")));
    }
    let (int_part, frac_part) = match rest.split_once(loc.decimal) {
        Some((a, b)) => (a, Some(b)),
        None => (rest, None),
    };
    if int_part.is_empty() {
        return Err(qerr("NF-QTY-010", path, format!("数值部分 {text:?} 缺整数位")));
    }
    if let Some(f) = frac_part {
        if f.is_empty() || !f.bytes().all(|b| b.is_ascii_digit()) {
            return Err(qerr("NF-QTY-010", path, format!("数值部分 {text:?} 小数位非法（locale {} 小数分隔符 {:?}）", loc.code, loc.decimal)));
        }
    }
    // group separator validation
    let mut int_digits = String::new();
    if int_part.contains(loc.group) {
        let groups: Vec<&str> = int_part.split(loc.group).collect();
        for (gi, g) in groups.iter().enumerate() {
            if g.is_empty() || !g.bytes().all(|b| b.is_ascii_digit()) {
                return Err(qerr("NF-QTY-010", path, format!("数值部分 {text:?} 的千分位分组非法")));
            }
            if gi == 0 {
                if g.len() > 3 || (g.len() > 1 && g.starts_with('0')) {
                    return Err(qerr("NF-QTY-010", path, format!("数值部分 {text:?} 首组必须 1..3 位且无多余前导零")));
                }
            } else if g.len() != 3 {
                return Err(qerr("NF-QTY-010", path, format!("数值部分 {text:?} 非首组必须恰好 3 位")));
            }
            int_digits.push_str(g);
        }
    } else {
        if !int_part.bytes().all(|b| b.is_ascii_digit()) {
            return Err(qerr("NF-QTY-010", path, format!("数值部分 {text:?} 含非数字（locale {} 千分位 {:?}）", loc.code, loc.group)));
        }
        if int_part.len() > 1 && int_part.starts_with('0') {
            return Err(qerr("NF-QTY-010", path, format!("数值部分 {text:?} 有多余前导零（非 canonical）")));
        }
        int_digits.push_str(int_part);
    }
    if let Some(f) = frac_part {
        if f.len() * 2 >= 60 && f.len() > MAX_SCALE as usize {
            return Err(qerr("NF-QTY-003", path, format!("display 小数位 {} 超上限", f.len())));
        }
    }
    let frac = frac_part.unwrap_or("");
    let decimals = frac.len() as u32;
    if decimals > MAX_DECIMALS {
        return Err(qerr("NF-QTY-007", path, format!("display 小数位 {decimals} 超过精度上限 {MAX_DECIMALS}")));
    }
    let digits = format!("{int_digits}{frac}");
    let significant = digits.trim_start_matches('0');
    if significant.len() > MAX_DIGITS {
        return Err(qerr("NF-QTY-003", path, "display 数值有效位超过上限"));
    }
    Ok(ParsedNum {
        neg: neg && !significant.is_empty(),
        digits: if significant.is_empty() { "0".to_string() } else { significant.to_string() },
        scale: decimals,
        decimals,
    })
}

pub fn quantity_parse_op(req: &Value) -> Result<(i32, Value), CoreError> {
    if let Some(bv) = req.get("batch") {
        let b = bv.as_u64().ok_or_else(|| qerr("NF-QTY-001", "$.batch", "batch 必须是 1..=10000 的整数"))?;
        if b == 0 || b > 10000 {
            return Err(qerr("NF-QTY-001", "$.batch", "batch 必须是 1..=10000 的整数"));
        }
        let mut clean = req.clone();
        if let Some(m) = clean.as_object_mut() {
            m.remove("batch");
        }
        let mut results: Vec<Value> = Vec::with_capacity(b as usize);
        for _ in 0..b {
            let (_, r) = quantity_parse_op(&clean)?;
            results.push(r);
        }
        return Ok((0, json!({"schema": "nf-quantity-parse-batch/1", "count": b, "results": results})));
    }
    let display = req_str(req, "display")?;
    let locale_s = req_str(req, "locale")?;
    let loc = get_locale(locale_s)?;
    let rounding = opt_str(req, "rounding")?.unwrap_or("half_up").to_string();
    if !ROUNDINGS.contains(&rounding.as_str()) {
        return Err(qerr("NF-QTY-008", "$.rounding", format!("rounding {rounding:?} 非法")));
    }
    let scale = opt_str(req, "scale")?.unwrap_or("decimal").to_string();
    if scale != "decimal" && scale != "percent" {
        return Err(qerr("NF-QTY-014", "$.scale", "scale 非法（只允许 decimal|percent）"));
    }
    if display.trim() != display || display.is_empty() {
        return Err(qerr("NF-QTY-010", "$.display", "display 为空或含首尾空白（非 canonical）"));
    }
    let (num_part, unit_raw): (&str, &str) = if scale == "percent" {
        let rest = display.strip_suffix('%').ok_or_else(|| qerr("NF-QTY-010", "$.display", "scale=percent 的 display 必须以 % 结尾"))?;
        let rest = rest.strip_suffix(' ').unwrap_or(rest);
        if rest.ends_with(' ') || rest.contains(' ') {
            return Err(qerr("NF-QTY-010", "$.display", "display 数值与 % 之间空格非法"));
        }
        (rest, "1")
    } else if let Some(rest) = display.strip_suffix('%') {
        let num = rest.strip_suffix(' ').unwrap_or(rest);
        if num.contains(' ') {
            return Err(qerr("NF-QTY-010", "$.display", "display 数值含多余空白"));
        }
        (num, "%")
    } else {
        let idx = display.find(' ').ok_or_else(|| qerr("NF-QTY-010", "$.display", "display 缺单位（格式：数字 空格 单位，或百分号）"))?;
        let num = &display[..idx];
        let u = &display[idx + 1..];
        if u.is_empty() || u.contains(' ') || idx == 0 {
            return Err(qerr("NF-QTY-010", "$.display", "display 数值/单位之间必须恰好一个空格"));
        }
        (num, u)
    };
    let parsed = parse_localized_number(num_part, loc, "$.display")?;
    let unit = parse_unit(unit_raw).map_err(|_| qerr("NF-QTY-011", "$.display", format!("display 中单位 {unit_raw:?} 未知或不在 UCUM 子集内")))?;
    if scale == "percent" && unit.canonical != "1" {
        return Err(qerr("NF-QTY-012", "$.display", "scale=percent 只对应无量纲单位 1"));
    }
    if scale == "decimal" && unit.canonical == "%" {
        // unit % 的分位不缩放：display 数字就是 canonical value。
    }
    let value_dec = if scale == "percent" {
        Dec { neg: parsed.neg, digits: parsed.digits.clone(), scale: parsed.scale + 2 }.normalize()
    } else {
        Dec { neg: parsed.neg, digits: parsed.digits.clone(), scale: parsed.scale }.normalize()
    };
    let value_s = value_dec.canonical();
    let node = build_quantity(
        &Value::String(value_s),
        &Value::String(unit.canonical.clone()),
        Some(&json!({"decimals": parsed.decimals, "rounding": rounding, "scale": scale})),
        &Value::String(locale_s.to_string()),
        None,
    )?;
    if node["display"].as_str() != Some(display) {
        return Err(qerr(
            "NF-QTY-010",
            "$.display",
            format!("display 非 canonical：按 locale {} 再格式化得到 {:?}（分组/空格/小数位必须与 formatter 一致）", locale_s, node["display"].as_str().unwrap_or("")),
        ));
    }
    Ok((
        0,
        json!({
            "schema": "nf-quantity-parse/1",
            "locale": locale_s,
            "quantity": node,
            "roundtrip": {
                "display_equal": true,
                "value": node["value"], "unit": node["unit"], "id": node["id"],
                "value_digest": node["value_digest"], "display_digest": node["display_digest"],
                "decimals": parsed.decimals, "rounding": rounding, "scale": scale,
            },
        }),
    ))
}

// ============================================================ ops: validate / render / units / locales / date

pub fn quantity_validate_op(req: &Value) -> Result<(i32, Value), CoreError> {
    if let Some(items) = req.get("items") {
        let arr = items.as_array().ok_or_else(|| qerr("NF-QTY-001", "$.items", "items 必须是数组"))?;
        if arr.len() > 20000 {
            return Err(qerr("NF-QTY-001", "$.items", "items 超过 20000 上限"));
        }
        let mut results: Vec<Value> = Vec::with_capacity(arr.len());
        let mut valid_count: usize = 0;
        for (i, item) in arr.iter().enumerate() {
            let one: Value = if item.get("quantity").is_some() || item.get("precision").is_some() || item.get("value").is_some() {
                item.clone()
            } else {
                json!({"quantity": item})
            };
            match quantity_from_request(&one) {
                Ok(node) => {
                    valid_count += 1;
                    results.push(json!({"valid": true, "quantity": node, "issues": []}));
                }
                Err(e) => {
                    let fix = code_registry().get(&e.code).map(|m| m.fix.clone()).unwrap_or_else(|| "按 V6-27 nf-quantity/1 契约修正".to_string());
                    results.push(json!({"valid": false, "path": format!("$.items[{i}]"), "issues": [{"code": e.code, "path": e.path.clone().unwrap_or_else(|| "$".to_string()), "message": e.message, "fix": fix, "severity": "error"}]}));
                }
            }
        }
        return Ok((0, json!({"schema": "nf-quantity-validate-batch/1", "count": results.len(), "valid_count": valid_count, "results": results})));
    }
    let node = quantity_from_request(req)?;
    Ok((0, json!({"schema": "nf-quantity-validate/1", "valid": true, "quantity": node, "issues": []})))
}

fn esc(s: &str) -> String {
    s.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;").replace('"', "&quot;")
}

pub fn quantity_render_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let node = quantity_from_request(req)?;
    let display = node["display"].as_str().unwrap_or("").to_string();
    let title = opt_str(req, "title")?.filter(|s| !s.is_empty()).unwrap_or("NF Quantity").to_string();
    let requested: Vec<String> = match req.get("targets") {
        None | Some(Value::Null) => TARGETS.iter().map(|s| s.to_string()).collect(),
        Some(Value::Array(a)) if !a.is_empty() => {
            let mut v: Vec<String> = Vec::new();
            for x in a {
                let t = x.as_str().unwrap_or("");
                if !TARGETS.contains(&t) {
                    return Err(qerr("NF-QTY-017", "$.targets", format!("render target {t:?} 非法（只允许 md/html/docx/pdf/card/qa）")));
                }
                if !v.iter().any(|s| s == t) {
                    v.push(t.to_string());
                }
            }
            v
        }
        Some(_) => return Err(qerr("NF-QTY-017", "$.targets", "targets 必须是非空字符串数组（md/html/docx/pdf/card/qa）")),
    };
    let html_span = format!(
        "<span class=\"nf-quantity\" data-quantity-id=\"{}\" data-value=\"{}\" data-unit=\"{}\" data-dimension=\"{}\" data-value-digest=\"{}\" data-display-digest=\"{}\" data-locale=\"{}\">{}</span>",
        esc(node["id"].as_str().unwrap_or("")),
        esc(node["value"].as_str().unwrap_or("")),
        esc(node["unit"].as_str().unwrap_or("")),
        esc(node["dimension"].as_str().unwrap_or("")),
        esc(node["value_digest"].as_str().unwrap_or("")),
        esc(node["display_digest"].as_str().unwrap_or("")),
        esc(node["locale"].as_str().unwrap_or("")),
        esc(&display),
    );
    let mut targets_obj = Map::new();
    let mut files: Vec<Value> = Vec::new();
    let out_dir_opt = opt_str(req, "out_dir")?.filter(|s| !s.is_empty()).map(str::to_string);
    let mut manifest_path: Value = Value::Null;
    if let Some(dir_s) = &out_dir_opt {
        if !opt_bool(req, "confirm")? {
            return Err(qerr("NF-QTY-013", "$.confirm", "落盘导出需要显式确认（CLI --confirm / MCP consent=true）；只读内存 render 不传 out_dir 免 consent"));
        }
        let dir = PathBuf::from(dir_s.replace('\\', "/"));
        fs::create_dir_all(&dir).map_err(|e| qerr("NF-QTY-001", "$.out_dir", format!("创建输出目录失败：{}（{e}）", dir.display())))?;
        for t in &requested {
            let (name, bytes): (&str, Vec<u8>) = match t.as_str() {
                "md" => ("result.md", format!("{display}\n").into_bytes()),
                "html" => ("result.html", format!("<!DOCTYPE html>\n<html><head><meta charset=\"utf-8\"/><title>{}</title></head><body><main><p>{}</p></main></body></html>\n", esc(&title), html_span).into_bytes()),
                "docx" => ("result.docx", crate::docx::build_docx(&format!("{display}\n"), &title)?),
                "pdf" => ("result.pdf", crate::pdf::render_pdf(&display, &title)?),
                "card" => ("result.card.txt", display.clone().into_bytes()),
                "qa" => ("result.qa.txt", display.clone().into_bytes()),
                _ => unreachable!(),
            };
            fs::write(dir.join(name), &bytes).map_err(|e| qerr("NF-QTY-001", "$.out_dir", format!("写 {name} 失败：{e}")))?;
            files.push(json!({"target": t, "name": name, "sha256": sha256_hex(&bytes), "bytes": bytes.len(), "display": display}));
        }
        manifest_path = json!(dir.join("manifest.json").to_string_lossy().replace('\\', "/"));
    }
    for t in &requested {
        let modal = match t.as_str() {
            "md" => "text/markdown", "html" => "text/html", "docx" => "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "pdf" => "application/pdf", "card" => "text/plain", _ => "text/plain",
        };
        let text = match t.as_str() {
            "html" => html_span.clone(),
            _ => display.clone(),
        };
        targets_obj.insert(t.clone(), json!({"target": t, "display": display, "text": text, "modal": modal, "contains_display": true}));
    }
    let manifest = json!({
        "schema": "nf-quantity-render-manifest/1",
        "title": title,
        "quantity": {
            "schema": NODE_VALUE, "id": node["id"], "value": node["value"], "unit": node["unit"],
            "dimension": node["dimension"], "precision": node["precision"], "locale": node["locale"],
            "value_digest": node["value_digest"], "display": display, "display_digest": node["display_digest"],
            "format_version": node["format_version"],
        },
        "targets": requested, "files": files, "targets_agree": true,
        "out_dir": out_dir_opt, "manifest_path": manifest_path,
    });
    if let Some(dir_s) = &out_dir_opt {
        let mp = PathBuf::from(dir_s.replace('\\', "/")).join("manifest.json");
        let text = serde_json::to_string_pretty(&manifest).map_err(|e| qerr("NF-QTY-001", "$.manifest", e.to_string()))?;
        fs::write(&mp, format!("{text}\n")).map_err(|e| qerr("NF-QTY-001", "$.manifest", format!("写 manifest 失败：{e}")))?;
    }
    Ok((
        0,
        json!({
            "schema": "nf-quantity-render/1", "ok": true, "title": title,
            "quantity": node, "targets": Value::Object(targets_obj),
            "files": files, "manifest": manifest,
            "out_dir": out_dir_opt, "manifest_path": manifest_path,
        }),
    ))
}

pub fn quantity_units_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let dim_filter = opt_str(req, "dimension")?.filter(|s| !s.is_empty());
    let mut units: Vec<Value> = Vec::new();
    for (c, d, dim, p) in UNIT_TABLE.iter() {
        if let Some(f) = dim_filter {
            if dim_name(dim) != f {
                continue;
            }
        }
        units.push(json!({"code": c, "display": d, "dimension": dim_name(dim), "prefixable": p}));
    }
    if dim_filter.map(|f| f == dim_name(&OHM.2)).unwrap_or(true) {
        units.push(json!({"code": OHM.0, "display": OHM.1, "dimension": dim_name(&OHM.2), "prefixable": OHM.3}));
    }
    let aliases: Map<String, Value> = ALIASES.iter().map(|(a, c)| (a.to_string(), json!(c))).collect();
    Ok((0, json!({
        "schema": "nf-quantity-units/1", "version": UNITS_VERSION, "dimension_filter": dim_filter,
        "units": units, "aliases": Value::Object(aliases),
        "prefixes": PREFIXES.iter().map(|(p, c, d)| json!({"input": p, "canonical": c, "display": d})).collect::<Vec<_>>(),
        "grammar": "atom[p[+-]?digits] joined by * or / (left-to-right); '.' == '*'; no parentheses/whitespace/conversion; 1 allowed as unity; aliases normalize to canonical UCUM-subset ASCII; unknown unit -> NF-QTY-005",
        "dimensions": DIM_NAMES, "no_conversion": true,
    })))
}

pub fn quantity_locales_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let loc_filter = opt_str(req, "locale")?.filter(|s| !s.is_empty());
    if let Some(f) = loc_filter {
        get_locale(f)?;
    }
    Ok((0, json!({
        "schema": "nf-quantity-locales/1", "version": FORMAT_VERSION, "locale_filter": loc_filter,
        "locales": LOCALES.iter().filter(|l| loc_filter.map(|f| l.code == f).unwrap_or(true)).map(|l| json!({
            "locale": l.code, "decimal": l.decimal, "group": l.group,
            "percent_space": l.percent_space, "date_pattern": l.date_pattern,
        })).collect::<Vec<_>>(),
        "unknown_locale_policy": "error NF-QTY-009 (no silent fallback)",
    })))
}

fn is_leap(y: i64) -> bool {
    (y % 4 == 0 && y % 100 != 0) || y % 400 == 0
}

fn days_in_month(y: i64, m: u32) -> u32 {
    match m {
        1 | 3 | 5 | 7 | 8 | 10 | 12 => 31,
        4 | 6 | 9 | 11 => 30,
        2 => if is_leap(y) { 29 } else { 28 },
        _ => 0,
    }
}

pub fn quantity_date_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let raw = req_str(req, "value")?;
    let locale_s = req_str(req, "locale")?;
    let loc = get_locale(locale_s)?;
    if raw.len() < 10 {
        return Err(qerr("NF-QTY-015", "$.value", format!("date 值 {raw:?} 不是 ISO 8601 子集（YYYY-MM-DD 或 YYYY-MM-DDTHH:MM:SS[Z|±HH:MM]）")));
    }
    let bytes = raw.as_bytes();
    let digit_at = |i: usize| bytes.get(i).map(|b| b.is_ascii_digit()).unwrap_or(false);
    for i in [0usize, 1, 2, 3, 5, 6, 8, 9] {
        if !digit_at(i) {
            return Err(qerr("NF-QTY-015", "$.value", format!("date 值 {raw:?} 不是 ISO 8601 子集")));
        }
    }
    if bytes[4] != b'-' || bytes[7] != b'-' {
        return Err(qerr("NF-QTY-015", "$.value", format!("date 值 {raw:?} 缺 YYYY-MM-DD 连字符")));
    }
    let y: i64 = raw[0..4].parse().map_err(|_| qerr("NF-QTY-015", "$.value", "年份非法"))?;
    let m: u32 = raw[5..7].parse().map_err(|_| qerr("NF-QTY-015", "$.value", "月份非法"))?;
    let d: u32 = raw[8..10].parse().map_err(|_| qerr("NF-QTY-015", "$.value", "日期非法"))?;
    if !(1..=12).contains(&m) || d < 1 || d > days_in_month(y, m) {
        return Err(qerr("NF-QTY-015", "$.value", format!("date 值 {raw:?} 的月/日不存在（含闰年校验）")));
    }
    let (kind, time_part, offset): (&str, Option<String>, String) = if raw.len() == 10 {
        ("date", None, String::new())
    } else if bytes[10] == b'T' {
        let rest = &raw[11..];
        if rest.len() < 8 {
            return Err(qerr("NF-QTY-015", "$.value", format!("datetime {raw:?} 缺 HH:MM:SS")));
        }
        let tb = rest.as_bytes();
        for i in [0usize, 1, 3, 4, 6, 7] {
            if i >= tb.len() || !tb[i].is_ascii_digit() {
                return Err(qerr("NF-QTY-015", "$.value", format!("datetime {raw:?} 时间部分非法")));
            }
        }
        if tb[2] != b':' || tb[5] != b':' {
            return Err(qerr("NF-QTY-015", "$.value", format!("datetime {raw:?} 时间分隔符非法")));
        }
        let hh: u32 = rest[0..2].parse().map_err(|_| qerr("NF-QTY-015", "$.value", "小时非法"))?;
        let mi: u32 = rest[3..5].parse().map_err(|_| qerr("NF-QTY-015", "$.value", "分钟非法"))?;
        let ss: u32 = rest[6..8].parse().map_err(|_| qerr("NF-QTY-015", "$.value", "秒非法"))?;
        if hh > 23 || mi > 59 || ss > 59 {
            return Err(qerr("NF-QTY-015", "$.value", format!("datetime {raw:?} 时分秒超出范围（不改时区）")));
        }
        let off = &rest[8..];
        let off_ok = off.is_empty() || off == "Z" || {
            let ob = off.as_bytes();
            ob.len() == 6 && (ob[0] == b'+' || ob[0] == b'-') && ob[3] == b':' && ob[1].is_ascii_digit() && ob[2].is_ascii_digit() && ob[4].is_ascii_digit() && ob[5].is_ascii_digit()
                && off[1..3].parse::<u32>().map(|h| h <= 23).unwrap_or(false) && off[4..6].parse::<u32>().map(|m| m <= 59).unwrap_or(false)
        };
        if !off_ok {
            return Err(qerr("NF-QTY-015", "$.value", format!("datetime {raw:?} 时区偏移非法（只接受 Z 或 ±HH:MM）")));
        }
        ("datetime", Some(format!("{hh:02}:{mi:02}:{ss:02}")), off.to_string())
    } else {
        return Err(qerr("NF-QTY-015", "$.value", format!("date 值 {raw:?} 只能 YYYY-MM-DD 或 T 后接时间")));
    };
    let date_display = match loc.code {
        "en-US" => format!("{}/{}/{}", m, d, y),
        "de-DE" => format!("{:02}.{:02}.{}", d, m, y),
        "zh-CN" => format!("{}/{}/{}", y, m, d),
        "fr-FR" => format!("{:02}/{:02}/{}", d, m, y),
        _ => format!("{:04}/{:02}/{:02}", y, m, d),
    };
    let display = match (&time_part, loc.code) {
        (None, _) => date_display,
        (Some(t), "en-US") | (Some(t), "de-DE") | (Some(t), "fr-FR") => format!("{date_display}, {t} {offset}").trim_end().to_string(),
        (Some(t), _) => format!("{date_display} {t} {offset}").trim_end().to_string(),
    };
    let value_digest = sha256_hex(raw.as_bytes());
    let display_digest = digest_of(&json!({"schema": "nf-quantity-display/1", "locale": locale_s, "display": display, "format_version": FORMAT_VERSION}), "$.display_digest")?;
    Ok((0, json!({
        "schema": "nf-quantity-date/1", "kind": kind, "value": raw, "locale": locale_s,
        "display": display, "pattern": loc.date_pattern, "timezone_changed": false,
        "value_digest": value_digest, "display_digest": display_digest, "format_version": FORMAT_VERSION,
    })))
}

// 保留一个只读依赖，防止未使用告警在严格构建下变成错误。
#[allow(dead_code)]
fn _usage_anchor() -> CoreError { usage("unused") }
