//! V6-23 可复算数字（nf-computed-number/1）：受限 formula AST → 精确十进制求值 → 带 recomputable 标记的数字节点。
//!
//! - 只认受限 AST enum op（sum/count/avg/min/max/ratio/percent/round/growth/yoy）；无字符串 eval/脚本/正则求值。
//! - 精确十进制/有理数：求和精确；除法只在最终声明精度处舍入一次（half_up/half_even/half_down/truncate），
//!   不走 f64；canonical value 是不带指数的十进制串，display 由 precision/scale/grouping 唯一决定。
//! - 空集/全 null/除 0/缺列/非数值列/缺期间 → NF-CALC-* 带 path/fix 的错误，不造假 0（count 空集=0 为数学恒等，显式注明）。
//! - 摘要：formula_digest/value_digest/computed_digest/trace_digest 全部 sha256(canonical)。
//! - 数据变：dataset-swap 应用时重算该槽位全部 computed-number（失败则拒绝换数据）；dataset-reassemble 只读重算并计入 output_digest；
//!   旧值/旧 trace 以 computed-number-traces/<id>-<computed_digest>.json 不可变快照保留，节点 history 指向它们。
//! - 三格式：number-render 把同一份 computed-number-doc AST（内联 computed_number 节点带 canonical display）渲染为 md/html/docx；
//!   三个渲染器都只读取该节点的 display，不在各自格式里重新 format/round。
//! - 写（number-save/number-render）必须 confirm=true（CLI --confirm / MCP consent），capability edit；读 op 免 consent。

use crate::canonical::{digest_value, sha256_hex};
use crate::dataset::{
    analyze_contract, load_contract_checked, load_dataset_file, load_slot_file,
    verify_dataset_value, ColumnDef,
};
use crate::error::{registry as code_registry, CoreError};
use crate::ops::{opt_bool, opt_str, req_str, req_value, usage};
use crate::schema::{validate, validate_def};
use serde_json::{json, Map, Value};
use std::cmp::Ordering;
use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

pub const ERROR_CODES: [&str; 16] = [
    "NF-CALC-001", "NF-CALC-002", "NF-CALC-003", "NF-CALC-004", "NF-CALC-005", "NF-CALC-006",
    "NF-CALC-007", "NF-CALC-008", "NF-CALC-009", "NF-CALC-010", "NF-CALC-011", "NF-CALC-012",
    "NF-CALC-013", "NF-CALC-014", "NF-CALC-015", "NF-CALC-016",
];

const NODE_SCHEMA: &str = "nf-computed-number";
const CHECK_SCHEMA: &str = "nf-computed-number-check";
const EVAL_SCHEMA: &str = "nf-computed-number-eval";
const TRACE_SCHEMA: &str = "nf-computed-number-trace";
const OPERATION_SCHEMA: &str = "nf-computed-number-operation";
const RENDER_SCHEMA: &str = "nf-computed-number-render";

const NODE_VALUE: &str = "nf-computed-number/1";
const CHECK_VALUE: &str = "nf-computed-number-check/1";
const EVAL_VALUE: &str = "nf-computed-number-eval/1";
const TRACE_VALUE: &str = "nf-computed-number-trace/1";
const OPERATION_VALUE: &str = "nf-computed-number-operation/1";
const RENDER_VALUE: &str = "nf-computed-number-render/1";

const NODE_DIR: &str = "computed-numbers";
const TRACE_DIR: &str = "computed-number-traces";

const MAX_DEPTH: usize = 12;
const MAX_NODES: usize = 64;
const MAX_WHERE_KEYS: usize = 16;
const MAX_MAG_DIGITS: usize = 400;
const MAX_SCALE: i64 = 60;
const MAX_HISTORY: usize = 200;

// ============================================================ errors / small helpers

fn calc_err(code: &str, path: impl Into<String>, message: impl Into<String>) -> CoreError {
    CoreError::new(code).with_message(message).at(path)
}

fn code_fix(code: &str) -> String {
    code_registry()
        .get(code)
        .map(|m| m.fix.clone())
        .unwrap_or_else(|| "按 V6-23 可复算数字契约修正（app/docs/CONTRACT.md §5.34）".to_string())
}

fn calc_issue(code: &str, path: impl Into<String>, message: impl Into<String>) -> Value {
    json!({
        "code": code, "path": path.into(), "message": message.into(),
        "fix": code_fix(code), "severity": "error",
    })
}

fn err_to_issue(e: &CoreError) -> Value {
    calc_issue(&e.code, e.path.clone().unwrap_or_else(|| "$".to_string()), e.message.clone())
}

fn err_of_issue(v: &Value) -> CoreError {
    let code = v["code"].as_str().unwrap_or("NF-CALC-001");
    let path = v["path"].as_str().unwrap_or("$");
    CoreError::new(code)
        .with_message(format!("{path}: {}", v["message"].as_str().unwrap_or("校验失败")))
        .at(path)
}

fn now_iso() -> String {
    let secs = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs() as i64)
        .unwrap_or(0);
    let days = secs.div_euclid(86400);
    let rem = secs.rem_euclid(86400);
    let (h, mi, s) = (rem / 3600, (rem % 3600) / 60, rem % 60);
    let z = days + 719468;
    let era = if z >= 0 { z } else { z - 146096 } / 146097;
    let doe = z - era * 146097;
    let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let y = if m <= 2 { y + 1 } else { y };
    format!("{y:04}-{m:02}-{d:02}T{h:02}:{mi:02}:{s:02}Z")
}

fn valid_num_id(s: &str) -> bool {
    let b = s.as_bytes();
    b.len() == 20
        && s.starts_with("num_")
        && b[4..].iter().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit())
}

fn read_json_file(p: &Path) -> Option<Value> {
    let bytes = fs::read(p).ok()?;
    serde_json::from_slice::<Value>(&bytes).ok()
}

fn write_text_atomic(p: &Path, text: &str) -> Result<(), CoreError> {
    let parent = p.parent().unwrap_or_else(|| Path::new("."));
    fs::create_dir_all(parent)
        .map_err(|e| calc_err("NF-CALC-013", "$.path", format!("创建目录失败：{}（{e}）", parent.display())))?;
    let tmp = parent.join(format!(
        ".{}.tmp-{}-{}",
        p.file_name().and_then(|x| x.to_str()).unwrap_or("write"),
        std::process::id(),
        SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0)
    ));
    fs::write(&tmp, text.as_bytes())
        .map_err(|e| calc_err("NF-CALC-013", "$.path", format!("写临时文件失败：{}（{e}）", tmp.display())))?;
    fs::rename(&tmp, p).map_err(|e| {
        let _ = fs::remove_file(&tmp);
        calc_err("NF-CALC-013", "$.path", format!("落盘改名失败：{}（{e}）", p.display()))
    })?;
    Ok(())
}

fn sorted_json_files(dir: &Path) -> Vec<PathBuf> {
    let mut out: Vec<PathBuf> = Vec::new();
    if let Ok(rd) = fs::read_dir(dir) {
        for e in rd.flatten() {
            let p = e.path();
            if p.is_file() && p.extension().and_then(|x| x.to_str()) == Some("json") {
                out.push(p);
            }
        }
    }
    out.sort();
    out
}

fn root_of(req: &Value) -> Result<PathBuf, CoreError> {
    let s = req_str(req, "root")?;
    if s.trim().is_empty() {
        return Err(usage("root 不能为空"));
    }
    Ok(PathBuf::from(s.replace('\\', "/")))
}

fn require_root_dir(root: &Path) -> Result<(), CoreError> {
    if !root.is_dir() {
        return Err(calc_err("NF-CALC-009", "$.root", format!("数据根不存在或不是目录：{}", root.display())));
    }
    Ok(())
}

fn require_confirm(req: &Value) -> Result<(), CoreError> {
    if !opt_bool(req, "confirm")? {
        return Err(calc_err(
            "NF-CALC-011",
            "$.confirm",
            "写操作需显式确认（CLI --confirm / MCP params._meta.consent=true）；无确认零副作用",
        ));
    }
    Ok(())
}

fn ensure_schema(name: &str, value: &Value) -> Result<(), CoreError> {
    if let Some(first) = validate(name, value).first() {
        return Err(calc_err(
            "NF-CALC-001",
            first.path.clone(),
            format!("内部结果未过 {name} schema：{}（path={}）", first.message, first.path),
        ));
    }
    Ok(())
}

fn formula_path(p: &str) -> String {
    if p == "$" {
        "$.formula".to_string()
    } else {
        format!("$.formula{}", &p[1..])
    }
}

// ============================================================ exact decimal / rational

const BASE: u64 = 1_000_000_000;

#[derive(Clone, Debug, PartialEq, Eq)]
struct Big {
    d: Vec<u32>, // little-endian, base 1e9, no trailing zero limbs
}

impl Big {
    fn zero() -> Self {
        Big { d: Vec::new() }
    }
    fn from_u64(mut v: u64) -> Self {
        let mut d = Vec::new();
        while v > 0 {
            d.push((v % BASE) as u32);
            v /= BASE;
        }
        Big { d }
    }
    fn from_dec(s: &str) -> Self {
        let bytes = s.as_bytes();
        let mut d: Vec<u32> = Vec::new();
        let mut i = bytes.len();
        while i > 0 {
            let start = i.saturating_sub(9);
            let mut v: u32 = 0;
            for b in &bytes[start..i] {
                v = v * 10 + (b - b'0') as u32;
            }
            d.push(v);
            i = start;
        }
        let mut b = Big { d };
        b.trim();
        b
    }
    fn trim(&mut self) {
        while let Some(&0) = self.d.last() {
            self.d.pop();
        }
    }
    fn is_zero(&self) -> bool {
        self.d.is_empty()
    }
    fn digits(&self) -> usize {
        if self.is_zero() {
            0
        } else {
            (self.d.len() - 1) * 9 + self.d[self.d.len() - 1].to_string().len()
        }
    }
    fn to_string_dec(&self) -> String {
        if self.is_zero() {
            return "0".to_string();
        }
        let mut s = self.d[self.d.len() - 1].to_string();
        for i in (0..self.d.len() - 1).rev() {
            s.push_str(&format!("{:09}", self.d[i]));
        }
        s
    }
    fn cmp_big(&self, o: &Big) -> Ordering {
        if self.d.len() != o.d.len() {
            return self.d.len().cmp(&o.d.len());
        }
        for i in (0..self.d.len()).rev() {
            if self.d[i] != o.d[i] {
                return self.d[i].cmp(&o.d[i]);
            }
        }
        Ordering::Equal
    }
    fn add(&self, o: &Big) -> Big {
        let n = self.d.len().max(o.d.len());
        let mut out = Vec::with_capacity(n + 1);
        let mut carry: u64 = 0;
        for i in 0..n {
            let a = *self.d.get(i).unwrap_or(&0) as u64;
            let b = *o.d.get(i).unwrap_or(&0) as u64;
            let s = a + b + carry;
            out.push((s % BASE) as u32);
            carry = s / BASE;
        }
        if carry > 0 {
            out.push(carry as u32);
        }
        Big { d: out }
    }
    fn sub(&self, o: &Big) -> Big {
        let mut out = Vec::with_capacity(self.d.len());
        let mut borrow: i64 = 0;
        for i in 0..self.d.len() {
            let a = self.d[i] as i64;
            let b = *o.d.get(i).unwrap_or(&0) as i64;
            let mut s = a - b - borrow;
            if s < 0 {
                s += BASE as i64;
                borrow = 1;
            } else {
                borrow = 0;
            }
            out.push(s as u32);
        }
        let mut b = Big { d: out };
        b.trim();
        b
    }
    fn mul_small(&self, m: u32) -> Big {
        if self.is_zero() || m == 0 {
            return Big::zero();
        }
        let mut out = Vec::with_capacity(self.d.len() + 1);
        let mut carry: u64 = 0;
        for &x in &self.d {
            let p = x as u64 * m as u64 + carry;
            out.push((p % BASE) as u32);
            carry = p / BASE;
        }
        while carry > 0 {
            out.push((carry % BASE) as u32);
            carry /= BASE;
        }
        Big { d: out }
    }
    fn mul(&self, o: &Big) -> Big {
        if self.is_zero() || o.is_zero() {
            return Big::zero();
        }
        let mut out = vec![0u64; self.d.len() + o.d.len()];
        for (i, &a) in self.d.iter().enumerate() {
            let mut carry: u64 = 0;
            for (j, &b) in o.d.iter().enumerate() {
                let cur = out[i + j] + a as u64 * b as u64 + carry;
                out[i + j] = cur % BASE;
                carry = cur / BASE;
            }
            let mut k = i + o.d.len();
            while carry > 0 {
                let cur = out[k] + carry;
                out[k] = cur % BASE;
                carry = cur / BASE;
                k += 1;
            }
        }
        let mut d: Vec<u32> = out.into_iter().map(|x| x as u32).collect();
        while let Some(&0) = d.last() {
            d.pop();
        }
        Big { d }
    }
    fn shift_push(&mut self, limb: u32) {
        if self.d.is_empty() && limb == 0 {
            return;
        }
        self.d.insert(0, limb);
    }
    fn div_rem(&self, o: &Big) -> (Big, Big) {
        if o.is_zero() {
            return (Big::zero(), Big::zero());
        }
        if self.cmp_big(o) == Ordering::Less {
            return (Big::zero(), self.clone());
        }
        if o.d.len() == 1 {
            let div = o.d[0] as u64;
            let mut q = vec![0u32; self.d.len()];
            let mut rem: u64 = 0;
            for i in (0..self.d.len()).rev() {
                let cur = rem * BASE + self.d[i] as u64;
                q[i] = (cur / div) as u32;
                rem = cur % div;
            }
            let mut qb = Big { d: q };
            qb.trim();
            return (qb, Big::from_u64(rem));
        }
        let n = self.d.len();
        let m = o.d.len();
        let mut q = vec![0u32; n - m + 1];
        let mut r = Big::zero();
        for i in (0..=n - m).rev() {
            r.shift_push(self.d[i]);
            let mut lo: u64 = 0;
            let mut hi: u64 = BASE;
            while lo + 1 < hi {
                let mid = (lo + hi) / 2;
                let prod = o.mul_small(mid as u32);
                if prod.cmp_big(&r) != Ordering::Greater {
                    lo = mid;
                } else {
                    hi = mid;
                }
            }
            q[i] = lo as u32;
            if lo > 0 {
                r = r.sub(&o.mul_small(lo as u32));
            }
        }
        let mut qb = Big { d: q };
        qb.trim();
        (qb, r)
    }
    fn mul_pow10(&self, k: usize) -> Big {
        if self.is_zero() || k == 0 {
            return self.clone();
        }
        let mut b = self.mul_small(10u32.pow((k % 9) as u32));
        let shift = k / 9;
        if shift > 0 {
            let mut d = vec![0u32; shift];
            d.extend_from_slice(&b.d);
            b.d = d;
        }
        b
    }
    fn div10(&self) -> Big {
        let mut q = vec![0u32; self.d.len()];
        let mut rem: u64 = 0;
        for i in (0..self.d.len()).rev() {
            let cur = rem * BASE + self.d[i] as u64;
            q[i] = (cur / 10) as u32;
            rem = cur % 10;
        }
        let mut b = Big { d: q };
        b.trim();
        b
    }
    fn rem10(&self) -> u32 {
        if self.d.is_empty() {
            0
        } else {
            self.d[0] % 10
        }
    }
    fn pow10(k: usize) -> Big {
        Big::from_u64(1).mul_pow10(k)
    }
}

fn guard_big(b: &Big, path: &str) -> Result<(), CoreError> {
    if b.digits() > MAX_MAG_DIGITS {
        return Err(calc_err(
            "NF-CALC-013",
            path,
            format!("数值超出上限（{} 位 > {MAX_MAG_DIGITS} 位）", b.digits()),
        ));
    }
    Ok(())
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Rounding {
    HalfUp,
    HalfEven,
    HalfDown,
    Truncate,
}

fn parse_rounding(s: &str) -> Option<Rounding> {
    match s {
        "half_up" => Some(Rounding::HalfUp),
        "half_even" => Some(Rounding::HalfEven),
        "half_down" => Some(Rounding::HalfDown),
        "truncate" => Some(Rounding::Truncate),
        _ => None,
    }
}

fn rounding_name(r: Rounding) -> &'static str {
    match r {
        Rounding::HalfUp => "half_up",
        Rounding::HalfEven => "half_even",
        Rounding::HalfDown => "half_down",
        Rounding::Truncate => "truncate",
    }
}

#[derive(Clone, Debug)]
struct Dec {
    neg: bool,
    mag: Big,
    scale: u32,
}

impl Dec {
    fn zero() -> Self {
        Dec { neg: false, mag: Big::zero(), scale: 0 }
    }
    fn normalize(mut self) -> Self {
        if self.mag.is_zero() {
            self.neg = false;
            self.scale = 0;
            return self;
        }
        while self.scale > 0 && self.mag.rem10() == 0 {
            self.mag = self.mag.div10();
            self.scale -= 1;
        }
        self
    }
    fn is_zero(&self) -> bool {
        self.mag.is_zero()
    }
    fn negate(&self) -> Dec {
        if self.is_zero() {
            self.clone()
        } else {
            Dec { neg: !self.neg, mag: self.mag.clone(), scale: self.scale }
        }
    }
    fn cmp_dec(&self, o: &Dec) -> Ordering {
        let s = self.scale.max(o.scale);
        let a = self.mag.mul_pow10((s - self.scale) as usize);
        let b = o.mag.mul_pow10((s - o.scale) as usize);
        match (self.neg, o.neg) {
            (true, false) => Ordering::Less,
            (false, true) => Ordering::Greater,
            (false, false) => a.cmp_big(&b),
            (true, true) => b.cmp_big(&a),
        }
    }
    fn add(&self, o: &Dec) -> Dec {
        let s = self.scale.max(o.scale);
        let a = self.mag.mul_pow10((s - self.scale) as usize);
        let b = o.mag.mul_pow10((s - o.scale) as usize);
        let (mag, neg) = if self.neg == o.neg {
            (a.add(&b), self.neg)
        } else {
            match a.cmp_big(&b) {
                Ordering::Greater => (a.sub(&b), self.neg),
                Ordering::Less => (b.sub(&a), o.neg),
                Ordering::Equal => (Big::zero(), false),
            }
        };
        Dec { neg, mag, scale: s }.normalize()
    }
    fn sub(&self, o: &Dec) -> Dec {
        self.add(&o.negate())
    }
    fn to_canonical_string(&self) -> String {
        let digits = self.mag.to_string_dec();
        let scale = self.scale as usize;
        let mut out = String::new();
        if self.neg && !self.mag.is_zero() {
            out.push('-');
        }
        if scale == 0 {
            out.push_str(&digits);
        } else if digits.len() <= scale {
            out.push_str("0.");
            for _ in 0..(scale - digits.len()) {
                out.push('0');
            }
            out.push_str(&digits);
        } else {
            let split = digits.len() - scale;
            out.push_str(&digits[..split]);
            out.push('.');
            out.push_str(&digits[split..]);
        }
        out
    }
}

fn parse_decimal(raw: &str) -> Option<Dec> {
    let s = raw.trim();
    if s.is_empty() {
        return None;
    }
    let (neg, rest) = if let Some(r) = s.strip_prefix('-') {
        (true, r)
    } else if let Some(r) = s.strip_prefix('+') {
        (false, r)
    } else {
        (false, s)
    };
    let (mant, exp) = match rest.find(|c| c == 'e' || c == 'E') {
        Some(i) => (&rest[..i], rest[i + 1..].parse::<i32>().ok()?),
        None => (rest, 0),
    };
    if exp.abs() > MAX_SCALE as i32 {
        return None;
    }
    let mut digits = String::new();
    let mut frac: i64 = 0;
    let mut seen_dot = false;
    for ch in mant.chars() {
        if ch == '.' {
            if seen_dot {
                return None;
            }
            seen_dot = true;
            continue;
        }
        if !ch.is_ascii_digit() {
            return None;
        }
        digits.push(ch);
        if seen_dot {
            frac += 1;
        }
    }
    if digits.is_empty() {
        return None;
    }
    let mut scale = frac - exp as i64;
    let trimmed = digits.trim_start_matches('0');
    let mut mag = Big::from_dec(if trimmed.is_empty() { "0" } else { trimmed });
    if mag.is_zero() {
        return Some(Dec::zero());
    }
    if scale < 0 {
        let k = (-scale) as usize;
        if k + mag.digits() > MAX_MAG_DIGITS {
            return None;
        }
        mag = mag.mul_pow10(k);
        scale = 0;
    }
    if scale > MAX_SCALE || mag.digits() > MAX_MAG_DIGITS {
        return None;
    }
    Some(Dec { neg, mag, scale: scale as u32 }.normalize())
}

fn dec_of_number(v: &Value, path: &str) -> Result<Dec, CoreError> {
    match v {
        Value::Number(n) => parse_decimal(&n.to_string()).ok_or_else(|| {
            calc_err("NF-CALC-013", path, format!("数值 {n} 无法解析为规范 decimal（超位数/非有限）"))
        }),
        _ => Err(calc_err("NF-CALC-003", path, "期望数值单元格")),
    }
}

#[derive(Clone, Debug)]
struct Rat {
    neg: bool,
    num: Big,
    den: Big,
}

impl Rat {
    fn zero() -> Rat {
        Rat { neg: false, num: Big::zero(), den: Big::from_u64(1) }
    }
    fn from_dec(d: &Dec) -> Rat {
        if d.is_zero() {
            return Rat::zero();
        }
        Rat { neg: d.neg, num: d.mag.clone(), den: Big::pow10(d.scale as usize) }
    }
    fn from_big(v: u64) -> Rat {
        if v == 0 {
            Rat::zero()
        } else {
            Rat { neg: false, num: Big::from_u64(v), den: Big::from_u64(1) }
        }
    }
    fn mul_int(&self, m: u32) -> Rat {
        if m == 0 || self.num.is_zero() {
            return Rat::zero();
        }
        Rat { neg: self.neg, num: self.num.mul_small(m), den: self.den.clone() }
    }
    fn mul(&self, o: &Rat) -> Rat {
        if self.num.is_zero() || o.num.is_zero() {
            return Rat::zero();
        }
        Rat { neg: self.neg != o.neg, num: self.num.mul(&o.num), den: self.den.mul(&o.den) }
    }
    fn div(&self, o: &Rat) -> Option<Rat> {
        if o.num.is_zero() {
            return None;
        }
        if self.num.is_zero() {
            return Some(Rat::zero());
        }
        Some(Rat { neg: self.neg != o.neg, num: self.num.mul(&o.den), den: self.den.mul(&o.num) })
    }
    fn sub(&self, o: &Rat) -> Rat {
        // a - b = (a.num*b.den - b.num*a.den) / (a.den*b.den) with signs
        let an = self.num.mul(&o.den);
        let bn = o.num.mul(&self.den);
        let (num, neg) = match (self.neg, o.neg) {
            (false, false) => match an.cmp_big(&bn) {
                Ordering::Greater | Ordering::Equal => (an.sub(&bn), false),
                Ordering::Less => (bn.sub(&an), true),
            },
            (true, true) => match bn.cmp_big(&an) {
                Ordering::Greater | Ordering::Equal => (bn.sub(&an), false),
                Ordering::Less => (an.sub(&bn), true),
            },
            (false, true) => (an.add(&bn), false),
            (true, false) => (an.add(&bn), true),
        };
        let den = self.den.mul(&o.den);
        if num.is_zero() {
            Rat::zero()
        } else {
            Rat { neg, num, den }
        }
    }
    fn round_to_dec(&self, decimals: u32, mode: Rounding) -> Dec {
        if self.num.is_zero() {
            return Dec::zero();
        }
        let scaled = self.num.mul_pow10(decimals as usize);
        let (q, r) = scaled.div_rem(&self.den);
        let inc = match mode {
            Rounding::Truncate => false,
            Rounding::HalfUp => r.mul_small(2).cmp_big(&self.den) != Ordering::Less,
            Rounding::HalfDown => r.mul_small(2).cmp_big(&self.den) == Ordering::Greater,
            Rounding::HalfEven => {
                let c = r.mul_small(2).cmp_big(&self.den);
                c == Ordering::Greater || (c == Ordering::Equal && q.d.first().map(|x| x & 1).unwrap_or(0) == 1)
            }
        };
        let mag = if inc { q.add(&Big::from_u64(1)) } else { q };
        Dec { neg: self.neg, mag, scale: decimals }.normalize()
    }
}

// ============================================================ precision / display

#[derive(Clone, Debug)]
struct Prec {
    decimals: u32,
    scale: String,
    rounding: Rounding,
    grouping: bool,
}

impl Prec {
    fn to_value(&self) -> Value {
        json!({
            "decimals": self.decimals, "scale": self.scale,
            "rounding": rounding_name(self.rounding), "grouping": self.grouping,
        })
    }
}

/// 补齐 precision 默认（rounding=half_up/grouping=false），并解析；默认 precision = {decimals:2, scale:decimal,...}。
fn normalize_precision(formula: &mut Value) -> Result<Prec, CoreError> {
    let Some(obj) = formula.as_object_mut() else {
        return Err(calc_err("NF-CALC-001", "$.formula", "formula 必须是 object"));
    };
    if !obj.contains_key("precision") {
        obj.insert(
            "precision".into(),
            json!({"decimals": 2, "scale": "decimal", "rounding": "half_up", "grouping": false}),
        );
    }
    let Some(p) = obj.get_mut("precision") else {
        return Err(calc_err("NF-CALC-008", "$.formula.precision", "precision 缺失"));
    };
    let Some(pm) = p.as_object_mut() else {
        return Err(calc_err("NF-CALC-008", "$.formula.precision", "precision 必须是 object"));
    };
    if !pm.contains_key("rounding") {
        pm.insert("rounding".into(), json!("half_up"));
    }
    if !pm.contains_key("grouping") {
        pm.insert("grouping".into(), json!(false));
    }
    let decimals = match pm.get("decimals").and_then(Value::as_i64) {
        Some(d) if (0..=12).contains(&d) => d as u32,
        Some(d) => {
            return Err(calc_err("NF-CALC-008", "$.formula.precision.decimals", format!("decimals {d} 超出 0..12")))
        }
        None => return Err(calc_err("NF-CALC-008", "$.formula.precision.decimals", "precision.decimals 必填整数 0..12")),
    };
    let scale = match pm.get("scale").and_then(Value::as_str) {
        Some(s) if s == "decimal" || s == "percent" => s.to_string(),
        Some(s) => {
            return Err(calc_err("NF-CALC-008", "$.formula.precision.scale", format!("scale {s:?} 只能 decimal|percent")))
        }
        None => return Err(calc_err("NF-CALC-008", "$.formula.precision.scale", "precision.scale 必填 decimal|percent")),
    };
    let rounding = match pm.get("rounding").and_then(Value::as_str).and_then(parse_rounding) {
        Some(r) => r,
        None => {
            return Err(calc_err(
                "NF-CALC-008",
                "$.formula.precision.rounding",
                "rounding 只能 half_up|half_even|half_down|truncate",
            ))
        }
    };
    let grouping = match pm.get("grouping") {
        Some(Value::Bool(b)) => *b,
        _ => return Err(calc_err("NF-CALC-008", "$.formula.precision.grouping", "grouping 必须是 bool")),
    };
    Ok(Prec { decimals, scale, rounding, grouping })
}

fn format_display(rounded: &Dec, decimals: u32, grouping: bool, suffix: &str) -> String {
    // rounded 是 normalize 过的 decimal（可能已去掉尾零）：先补齐到 decimals 位再切整数/小数。
    let d = decimals as usize;
    let mut digits = rounded.mag.to_string_dec();
    let sc = rounded.scale as usize;
    if sc < d {
        digits.push_str(&"0".repeat(d - sc));
    } else if sc > d {
        // 不应发生（round_to_dec 之后 scale<=decimals）；保守地按 decimal 点截断。
        let cut = sc - d;
        if cut < digits.len() {
            digits.truncate(digits.len() - cut);
        } else {
            digits = "0".to_string();
        }
    }
    let (int_part, frac_part) = if d == 0 {
        (digits, String::new())
    } else if digits.len() <= d {
        ("0".to_string(), format!("{}{}", "0".repeat(d - digits.len()), digits))
    } else {
        let split = digits.len() - d;
        (digits[..split].to_string(), digits[split..].to_string())
    };
    let grouped = if grouping {
        let chars: Vec<char> = int_part.chars().collect();
        let mut g = String::new();
        for (i, c) in chars.iter().enumerate() {
            if i > 0 && (chars.len() - i) % 3 == 0 {
                g.push(',');
            }
            g.push(*c);
        }
        g
    } else {
        int_part
    };
    let mut out = String::new();
    if rounded.neg && !rounded.mag.is_zero() {
        out.push('-');
    }
    out.push_str(&grouped);
    if d > 0 {
        out.push('.');
        out.push_str(&frac_part);
    }
    out.push_str(suffix);
    out
}

fn unit_of(op: &str, prec: &Prec) -> &'static str {
    if prec.scale == "percent" || op == "percent" {
        "percent"
    } else if op == "count" {
        "count"
    } else if matches!(op, "ratio" | "growth" | "yoy") {
        "ratio"
    } else {
        "number"
    }
}

/// 按声明精度对最终有理数只舍入一次；percent scale 的 canonical value 是无量纲分数（display 才是 ×100 的百分数）。
fn finalize(rat: &Rat, prec: &Prec, op: &str) -> Result<(String, String, String), CoreError> {
    if op == "percent" && prec.scale == "percent" {
        return Err(calc_err(
            "NF-CALC-015",
            "$.formula.precision.scale",
            "percent op 不能再配 precision.scale=percent（会双重缩放）；用 ratio+scale=percent 或 percent+scale=decimal",
        ));
    }
    let unit = unit_of(op, prec);
    let (rounded, suffix) = if prec.scale == "percent" {
        let scaled = rat.mul_int(100);
        let r = scaled.round_to_dec(prec.decimals, prec.rounding);
        guard_big(&r.mag, "$.formula.precision")?;
        (r, "%")
    } else {
        let r = rat.round_to_dec(prec.decimals, prec.rounding);
        guard_big(&r.mag, "$.formula.precision")?;
        (r, if op == "percent" { "%" } else { "" })
    };
    let value_dec = if prec.scale == "percent" {
        Dec { neg: rounded.neg, mag: rounded.mag.clone(), scale: rounded.scale + 2 }.normalize()
    } else {
        rounded.clone()
    };
    let value = value_dec.to_canonical_string();
    let display = format_display(&rounded, prec.decimals, prec.grouping, suffix);
    Ok((value, display, unit.to_string()))
}

// ============================================================ formula text / complexity / semantic checks

fn where_text(w: &Value) -> String {
    let Some(m) = w.as_object() else {
        return String::new();
    };
    if m.is_empty() {
        return String::new();
    }
    let mut parts: Vec<String> = Vec::new();
    for (k, v) in m {
        let vs = match v {
            Value::String(s) => format!("{s:?}"),
            other => other.to_string(),
        };
        parts.push(format!("{k}={vs}"));
    }
    format!(" where {}", parts.join(" and "))
}

fn agg_text(op: &str, e: &Value) -> String {
    let w = e.get("where").map(where_text).unwrap_or_default();
    match e.get("column").and_then(Value::as_str) {
        Some(c) => format!("{op}({c}{w})"),
        None => format!("{op}(*{w})"),
    }
}

fn formula_text(e: &Value) -> String {
    let op = e["op"].as_str().unwrap_or("");
    match op {
        "sum" | "count" | "avg" | "min" | "max" => agg_text(op, e),
        "ratio" => format!("({}) / ({})", formula_text(&e["numerator"]), formula_text(&e["denominator"])),
        "percent" => format!("percent({})", formula_text(&e["value"])),
        "round" => format!(
            "round({}, {}, {})",
            formula_text(&e["value"]),
            e["decimals"].as_u64().unwrap_or(0),
            e["mode"].as_str().unwrap_or("half_up")
        ),
        "growth" => {
            let v = formula_text(&e["value"]);
            let p = formula_text(&e["previous"]);
            format!("(({v}) - ({p})) / ({p})")
        }
        "yoy" => format!(
            "yoy({}, time_column={}, grain={}, offset={}{}{})",
            formula_text(&e["metric"]),
            e["time_column"].as_str().unwrap_or(""),
            e["grain"].as_str().unwrap_or(""),
            e["offset"].as_i64().unwrap_or(0),
            e.get("require_unique_period").and_then(Value::as_bool).unwrap_or(false).then_some(", require_unique_period=true").unwrap_or(""),
            e.get("where").map(where_text).unwrap_or_default()
        ),
        _ => format!("<unknown:{op}>"),
    }
}

fn child_exprs<'a>(e: &'a Value, out: &mut Vec<&'a Value>) {
    match e["op"].as_str().unwrap_or("") {
        "ratio" => {
            if let Some(v) = e.get("numerator") { out.push(v); }
            if let Some(v) = e.get("denominator") { out.push(v); }
        }
        "percent" | "round" => {
            if let Some(v) = e.get("value") { out.push(v); }
        }
        "growth" => {
            if let Some(v) = e.get("value") { out.push(v); }
            if let Some(v) = e.get("previous") { out.push(v); }
        }
        "yoy" => {
            if let Some(v) = e.get("metric") { out.push(v); }
        }
        _ => {}
    }
}

fn check_complexity(formula: &Value) -> Result<(), CoreError> {
    fn walk(e: &Value, depth: usize, nodes: &mut usize) -> Result<(), CoreError> {
        if depth > MAX_DEPTH {
            return Err(calc_err("NF-CALC-010", "$.formula", format!("公式嵌套深度超过 {MAX_DEPTH}")));
        }
        *nodes += 1;
        if *nodes > MAX_NODES {
            return Err(calc_err("NF-CALC-010", "$.formula", format!("公式节点数超过 {MAX_NODES}")));
        }
        let mut kids: Vec<&Value> = Vec::new();
        child_exprs(e, &mut kids);
        for k in kids {
            walk(k, depth + 1, nodes)?;
        }
        Ok(())
    }
    let mut n = 0usize;
    walk(formula, 1, &mut n)
}

fn find_col<'a>(cols: &'a [ColumnDef], name: &str) -> Option<&'a ColumnDef> {
    cols.iter().find(|c| c.name == name)
}

fn check_where(w: &Value, path: &str, cols: &[ColumnDef], issues: &mut Vec<Value>) {
    let Some(m) = w.as_object() else {
        return;
    };
    if m.len() > MAX_WHERE_KEYS {
        issues.push(calc_issue(
            "NF-CALC-004",
            path,
            format!("where 条件数 {} 超过上限 {MAX_WHERE_KEYS}", m.len()),
        ));
        return;
    }
    for (k, v) in m {
        let Some(cd) = find_col(cols, k) else {
            issues.push(calc_issue(
                "NF-CALC-004",
                format!("{path}.{k}"),
                format!("where 列 {k:?} 不存在于契约（可用列：{}）", cols.iter().map(|c| c.name.clone()).collect::<Vec<_>>().join(",")),
            ));
            continue;
        };
        let ok = match v {
            Value::Null => true,
            Value::String(_) => matches!(cd.ty.as_str(), "string" | "enum" | "date"),
            Value::Bool(_) => cd.ty == "boolean",
            Value::Number(n) => matches!(cd.ty.as_str(), "integer" | "number") && (n.is_i64() || n.is_u64()),
            _ => false,
        };
        if !ok {
            issues.push(calc_issue(
                "NF-CALC-004",
                format!("{path}.{k}"),
                format!("where 过滤 {k:?} 的字面量类型与列类型 {} 不符（只收静态 string/integer/boolean/null；number 列只收整数字面量）", cd.ty),
            ));
        }
    }
}

fn check_expr(e: &Value, path: &str, cols: &[ColumnDef], issues: &mut Vec<Value>) {
    let op = e["op"].as_str().unwrap_or("");
    match op {
        "sum" | "avg" | "min" | "max" => {
            if let Some(c) = e.get("column").and_then(Value::as_str) {
                match find_col(cols, c) {
                    None => issues.push(calc_issue(
                        "NF-CALC-002",
                        format!("{path}.column"),
                        format!("列 {c:?} 不存在于契约（可用列：{}）", cols.iter().map(|x| x.name.clone()).collect::<Vec<_>>().join(",")),
                    )),
                    Some(cd) if !matches!(cd.ty.as_str(), "integer" | "number") => issues.push(calc_issue(
                        "NF-CALC-003",
                        format!("{path}.column"),
                        format!("{op} 需要 integer/number 数值列，列 {c:?} 类型是 {}（不做字符串转数）", cd.ty),
                    )),
                    _ => {}
                }
            }
            if let Some(w) = e.get("where") {
                check_where(w, &format!("{path}.where"), cols, issues);
            }
        }
        "count" => {
            if let Some(c) = e.get("column").and_then(Value::as_str) {
                if find_col(cols, c).is_none() {
                    issues.push(calc_issue(
                        "NF-CALC-002",
                        format!("{path}.column"),
                        format!("列 {c:?} 不存在于契约（count 可用任意类型列）"),
                    ));
                }
            }
            if let Some(w) = e.get("where") {
                check_where(w, &format!("{path}.where"), cols, issues);
            }
        }
        "ratio" => {
            check_expr(&e["numerator"], &format!("{path}.numerator"), cols, issues);
            check_expr(&e["denominator"], &format!("{path}.denominator"), cols, issues);
        }
        "percent" | "round" => check_expr(&e["value"], &format!("{path}.value"), cols, issues),
        "growth" => {
            check_expr(&e["value"], &format!("{path}.value"), cols, issues);
            check_expr(&e["previous"], &format!("{path}.previous"), cols, issues);
        }
        "yoy" => {
            check_expr(&e["metric"], &format!("{path}.metric"), cols, issues);
            if let Some(tc) = e.get("time_column").and_then(Value::as_str) {
                match find_col(cols, tc) {
                    None => issues.push(calc_issue(
                        "NF-CALC-002",
                        format!("{path}.time_column"),
                        format!("yoy 时间列 {tc:?} 不存在于契约"),
                    )),
                    Some(cd) if cd.ty != "date" => issues.push(calc_issue(
                        "NF-CALC-007",
                        format!("{path}.time_column"),
                        format!("yoy 的 time_column {tc:?} 必须是 date 列，实际 {}（不把字符串当日期）", cd.ty),
                    )),
                    _ => {}
                }
            }
            let off = e["offset"].as_i64().unwrap_or(0);
            if !(1..=120).contains(&off) {
                issues.push(calc_issue(
                    "NF-CALC-007",
                    format!("{path}.offset"),
                    format!("yoy offset={off} 越界（1..120）"),
                ));
            }
            if let Some(w) = e.get("where") {
                check_where(w, &format!("{path}.where"), cols, issues);
            }
        }
        _ => {}
    }
}

fn semantic_issues(formula: &Value, cols: &[ColumnDef]) -> Vec<Value> {
    let mut issues = Vec::new();
    check_expr(formula, "$.formula", cols, &mut issues);
    issues
}

// ============================================================ dataset contexts

#[derive(Clone, Debug)]
pub(crate) struct DatasetCtx {
    pub ds: Value,
    pub columns: Vec<ColumnDef>,
    pub dataset_id: String,
    pub slot: String,
}

/// 读取并 verify 数据集 + 契约；任何不可用 → NF-CALC-009（不拿坏/旧数据算数）。
pub(crate) fn load_ctx(root: &Path, dataset_id: &str) -> Result<DatasetCtx, CoreError> {
    let (ds, _) = load_dataset_file(root, dataset_id)?.ok_or_else(|| {
        calc_err("NF-CALC-009", "$.dataset_id", format!("数据集 {dataset_id} 不存在（先 nf dataset list/import）"))
    })?;
    let verify = verify_dataset_value(root, &ds, None);
    if verify["verdict"].as_str() != Some("pass") {
        let msg = verify["issues"].as_array().and_then(|a| a.first()).and_then(|i| i["message"].as_str()).unwrap_or("dataset verify 未通过");
        return Err(calc_err(
            "NF-CALC-009",
            "$.dataset_id",
            format!("数据集 {dataset_id} 校验未通过：{msg}（verdict={}）", verify["verdict"].as_str().unwrap_or("")),
        ));
    }
    let cid = ds["contract_id"].as_str().unwrap_or("");
    let cver = ds["contract_version"].as_str().unwrap_or("");
    let lc = load_contract_checked(root, cid, Some(cver)).map_err(|e| {
        calc_err("NF-CALC-009", "$.dataset.contract", format!("数据集 {dataset_id} 的契约 {cid}@{cver} 不可用：{}", e.message))
    })?;
    let an = analyze_contract(&lc.contract);
    if let Some(first) = an.issues.first() {
        return Err(calc_err("NF-CALC-009", "$.dataset.contract", format!("数据集 {dataset_id} 的契约校验失败：{}", first["message"].as_str().unwrap_or(""))));
    }
    let slot = ds["slot"].as_str().unwrap_or("").to_string();
    let dataset_id = ds["id"].as_str().unwrap_or("").to_string();
    Ok(DatasetCtx { ds, columns: an.columns, dataset_id, slot })
}

fn resolve_target_dataset(root: &Path, req: &Value) -> Result<String, CoreError> {
    if let Some(id) = opt_str(req, "dataset_id")?.filter(|s| !s.is_empty()) {
        return Ok(id.to_string());
    }
    if let Some(slot) = opt_str(req, "slot")?.filter(|s| !s.is_empty()) {
        let Some(s) = load_slot_file(root, slot)? else {
            return Err(calc_err("NF-CALC-009", "$.slot", format!("数据槽位 {slot} 不存在（先 nf dataset slot save）")));
        };
        if let Some(id) = s["dataset_id"].as_str() {
            return Ok(id.to_string());
        }
        return Err(calc_err("NF-CALC-009", "$.slot", format!("槽位 {slot} 还没有绑定数据集（先 nf dataset import/slot save）")));
    }
    Err(usage("需要 slot 或 dataset_id 来定位求值数据集"))
}

// ============================================================ evaluator

#[derive(Clone, Default)]
struct EvalState {
    aggregates: Vec<Value>,
    filters: Vec<Value>,
    used_rows: BTreeSet<usize>,
    roles: BTreeMap<String, BTreeSet<String>>,
    time: Value,
}

impl EvalState {
    fn new() -> Self {
        EvalState { aggregates: Vec::new(), filters: Vec::new(), used_rows: BTreeSet::new(), roles: BTreeMap::new(), time: Value::Null }
    }
    fn role(&mut self, col: &str, role: &str) {
        self.roles.entry(col.to_string()).or_default().insert(role.to_string());
    }
}

fn row_matches_where(row: &Value, where_obj: &Map<String, Value>) -> bool {
    for (k, want) in where_obj {
        let cell = row.get(k).unwrap_or(&Value::Null);
        let ok = match want {
            Value::Null => cell.is_null(),
            Value::String(s) => cell.as_str() == Some(s.as_str()),
            Value::Bool(b) => cell.as_bool() == Some(*b),
            Value::Number(n) => {
                if let (Some(wi), Some(ci)) = (n.as_i64(), cell.as_i64()) {
                    wi == ci
                } else {
                    match cell.as_f64() {
                        Some(f) => n.as_f64().map(|w| w == f).unwrap_or(false),
                        None => false,
                    }
                }
            }
            _ => false,
        };
        if !ok {
            return false;
        }
    }
    true
}

fn eval_aggregate(
    e: &Value,
    ctx: &DatasetCtx,
    scope: Option<&BTreeSet<usize>>,
    path: &str,
    st: &mut EvalState,
    period: Option<&str>,
) -> Result<Rat, CoreError> {
    let op = e["op"].as_str().unwrap_or("");
    if !matches!(op, "sum" | "count" | "avg" | "min" | "max") {
        return Err(calc_err("NF-CALC-001", path, format!("未知聚合 op {op}")));
    }
    let column = e.get("column").and_then(Value::as_str);
    if let Some(c) = column {
        st.role(c, "aggregate");
    }
    let wobj = e.get("where").and_then(Value::as_object);
    if let Some(w) = wobj {
        if !w.is_empty() {
            for k in w.keys() {
                st.role(k, "filter");
            }
            st.filters.push(json!({"path": path, "where": e["where"].clone()}));
        }
    }
    let rows: &[Value] = match ctx.ds["rows"].as_array() {
        Some(a) => a.as_slice(),
        None => &[],
    };
    let mut matched: u64 = 0;
    let mut nonnull: u64 = 0;
    let mut nulls: u64 = 0;
    let mut sum = Dec::zero();
    let mut mn: Option<Dec> = None;
    let mut mx: Option<Dec> = None;
    let mut used_idx: Vec<usize> = Vec::new();
    for (i, row) in rows.iter().enumerate() {
        if let Some(s) = scope {
            if !s.contains(&i) {
                continue;
            }
        }
        if let Some(w) = wobj {
            if !w.is_empty() && !row_matches_where(row, w) {
                continue;
            }
        }
        matched += 1;
        if op == "count" {
            match column {
                None => {
                    nonnull += 1;
                    used_idx.push(i);
                }
                Some(c) => {
                    if row.get(c).map(|v| !v.is_null()).unwrap_or(false) {
                        nonnull += 1;
                        used_idx.push(i);
                    } else {
                        nulls += 1;
                    }
                }
            }
            continue;
        }
        let col = column.unwrap_or("");
        match row.get(col) {
            None | Some(Value::Null) => nulls += 1,
            Some(v) => {
                let d = dec_of_number(v, &format!("{path}.column"))?;
                sum = sum.add(&d);
                guard_big(&sum.mag, path)?;
                if op == "min" && (mn.is_none() || d.cmp_dec(mn.as_ref().unwrap()) == Ordering::Less) {
                    mn = Some(d.clone());
                }
                if op == "max" && (mx.is_none() || d.cmp_dec(mx.as_ref().unwrap()) == Ordering::Greater) {
                    mx = Some(d.clone());
                }
                nonnull += 1;
                used_idx.push(i);
            }
        }
    }
    for i in used_idx {
        st.used_rows.insert(i);
    }
    let dep = json!({
        "path": path, "op": op,
        "column": column.map(|c| json!(c)).unwrap_or(Value::Null),
        "where": if wobj.is_some() { e["where"].clone() } else { Value::Null },
        "rows_matched": matched, "rows_used": nonnull, "null_rows": nulls,
        "period": period.map(|p| json!(p)).unwrap_or(Value::Null),
    });
    st.aggregates.push(dep);
    if op == "count" {
        return Ok(Rat::from_big(nonnull));
    }
    if matched == 0 {
        return Err(calc_err("NF-CALC-005", path, format!("空集：{op} 没有匹配 where 的行（不造假 0）")));
    }
    if nonnull == 0 {
        return Err(calc_err("NF-CALC-005", path, format!("全 null：{op} 的列 {column:?} 在匹配行中全为 null（不造假 0）")));
    }
    let sum_rat = Rat::from_dec(&sum);
    let out = match op {
        "sum" => sum_rat,
        "avg" => sum_rat.div(&Rat::from_big(nonnull)).ok_or_else(|| calc_err("NF-CALC-006", path, "avg 除数为 0"))?,
        "min" => Rat::from_dec(mn.as_ref().unwrap()),
        "max" => Rat::from_dec(mx.as_ref().unwrap()),
        _ => unreachable!(),
    };
    Ok(out)
}

fn eval_expr(
    e: &Value,
    ctx: &DatasetCtx,
    scope: Option<&BTreeSet<usize>>,
    path: &str,
    st: &mut EvalState,
) -> Result<Rat, CoreError> {
    let op = e["op"].as_str().unwrap_or("");
    match op {
        "sum" | "count" | "avg" | "min" | "max" => eval_aggregate(e, ctx, scope, path, st, None),
        "ratio" => {
            let n = eval_expr(&e["numerator"], ctx, scope, &format!("{path}.numerator"), st)?;
            let d = eval_expr(&e["denominator"], ctx, scope, &format!("{path}.denominator"), st)?;
            n.div(&d).ok_or_else(|| calc_err("NF-CALC-006", format!("{path}.denominator"), "ratio 分母为 0（不静默输出 0）"))
        }
        "percent" => {
            let v = eval_expr(&e["value"], ctx, scope, &format!("{path}.value"), st)?;
            Ok(v.mul_int(100))
        }
        "round" => {
            let v = eval_expr(&e["value"], ctx, scope, &format!("{path}.value"), st)?;
            let dec = e["decimals"].as_u64().unwrap_or(0) as u32;
            let mode = e["mode"].as_str().and_then(parse_rounding).unwrap_or(Rounding::HalfUp);
            let d = v.round_to_dec(dec, mode);
            guard_big(&d.mag, path)?;
            Ok(Rat::from_dec(&d))
        }
        "growth" => {
            let v = eval_expr(&e["value"], ctx, scope, &format!("{path}.value"), st)?;
            let p = eval_expr(&e["previous"], ctx, scope, &format!("{path}.previous"), st)?;
            let diff = v.sub(&p);
            guard_big(&diff.num, path)?;
            diff.div(&p).ok_or_else(|| calc_err("NF-CALC-006", format!("{path}.previous"), "growth 的 previous 为 0（不静默输出 0）"))
        }
        "yoy" => eval_yoy(e, ctx, path, st),
        _ => Err(calc_err("NF-CALC-001", path, format!("未知 op {op}（只允许受限 AST enum）"))),
    }
}

fn date_parts(s: &str) -> Option<(i64, u32, u32)> {
    let b = s.as_bytes();
    if b.len() != 10 || b[4] != b'-' || b[7] != b'-' {
        return None;
    }
    let y: i64 = s[0..4].parse().ok()?;
    let m: u32 = s[5..7].parse().ok()?;
    let d: u32 = s[8..10].parse().ok()?;
    if y < 1 || !(1..=12).contains(&m) || !(1..=31).contains(&d) {
        return None;
    }
    Some((y, m, d))
}

fn key_from_ym(y: i64, m: u32, grain: &str) -> String {
    match grain {
        "year" => format!("{y:04}"),
        "quarter" => format!("{y:04}-Q{}", (m - 1) / 3 + 1),
        _ => format!("{y:04}-{m:02}"),
    }
}

fn period_key(date: &str, grain: &str) -> Option<String> {
    let (y, m, _) = date_parts(date)?;
    if y < 1 || y > 9999 {
        return None;
    }
    Some(key_from_ym(y, m, grain))
}

fn key_start(key: &str, grain: &str) -> Option<(i64, u32)> {
    if grain == "year" {
        let y: i64 = key.parse().ok()?;
        Some((y, 1))
    } else if grain == "quarter" {
        let (y, q) = key.split_once("-Q")?;
        let y: i64 = y.parse().ok()?;
        let q: u32 = q.parse().ok()?;
        if !(1..=4).contains(&q) {
            return None;
        }
        Some((y, (q - 1) * 3 + 1))
    } else {
        let (y, m) = key.split_once('-')?;
        let y: i64 = y.parse().ok()?;
        let m: u32 = m.parse().ok()?;
        if !(1..=12).contains(&m) {
            return None;
        }
        Some((y, m))
    }
}

fn days_in_month(y: i64, m: u32) -> u32 {
    let leap = (y % 4 == 0 && y % 100 != 0) || y % 400 == 0;
    match m {
        1 | 3 | 5 | 7 | 8 | 10 | 12 => 31,
        4 | 6 | 9 | 11 => 30,
        2 => {
            if leap {
                29
            } else {
                28
            }
        }
        _ => 30,
    }
}

fn period_bounds(key: &str, grain: &str) -> Option<(String, String)> {
    let (y, m) = key_start(key, grain)?;
    let span: i64 = match grain {
        "year" => 12,
        "quarter" => 3,
        _ => 1,
    };
    let start = format!("{y:04}-{m:02}-01");
    let total = y * 12 + (m as i64 - 1) + span - 1;
    let ey = total.div_euclid(12);
    let em = (total.rem_euclid(12) + 1) as u32;
    let end = format!("{ey:04}-{em:02}-{:02}", days_in_month(ey, em));
    Some((start, end))
}

fn shift_period(key: &str, grain: &str, offset: i64) -> Option<String> {
    let (y, m) = key_start(key, grain)?;
    let step: i64 = match grain {
        "year" => 12,
        "quarter" => 3,
        _ => 1,
    };
    let total = y.checked_mul(12)?.checked_add(m as i64 - 1)?.checked_sub(offset.checked_mul(step)?)?;
    let ny = total.div_euclid(12);
    let nm = (total.rem_euclid(12) + 1) as u32;
    if ny < 1 || ny > 9999 {
        return None;
    }
    Some(key_from_ym(ny, nm, grain))
}

fn eval_yoy(e: &Value, ctx: &DatasetCtx, path: &str, st: &mut EvalState) -> Result<Rat, CoreError> {
    let metric = &e["metric"];
    let tcol = e["time_column"].as_str().unwrap_or("");
    let grain = e["grain"].as_str().unwrap_or("year");
    let offset = e["offset"].as_i64().unwrap_or(1);
    st.role(tcol, "time");
    let wobj = e.get("where").and_then(Value::as_object);
    if let Some(w) = wobj {
        if !w.is_empty() {
            for k in w.keys() {
                st.role(k, "filter");
            }
            st.filters.push(json!({"path": path, "where": e["where"].clone()}));
        }
    }
    if let Some(tc) = find_col(&ctx.columns, tcol) {
        let _ = tc;
    }
    let rows: &[Value] = match ctx.ds["rows"].as_array() {
        Some(a) => a.as_slice(),
        None => &[],
    };
    let mut periods: BTreeMap<String, BTreeSet<usize>> = BTreeMap::new();
    for (i, row) in rows.iter().enumerate() {
        if let Some(w) = wobj {
            if !w.is_empty() && !row_matches_where(row, w) {
                continue;
            }
        }
        let Some(ts) = row.get(tcol).and_then(Value::as_str) else {
            continue;
        };
        let Some(key) = period_key(ts, grain) else {
            continue;
        };
        periods.entry(key).or_default().insert(i);
    }
    let Some((cur_key, cur_rows)) = periods.iter().next_back() else {
        return Err(calc_err("NF-CALC-007", path, format!("yoy 无可用期间：where 过滤后没有带合法日期时间列 {tcol:?} 的行")));
    };
    let Some(prev_key) = shift_period(cur_key, grain, offset) else {
        return Err(calc_err("NF-CALC-007", format!("{path}.offset"), format!("yoy 上期期间越界（当前 {cur_key}, grain={grain}, offset={offset}）")));
    };
    let Some(prev_rows) = periods.get(&prev_key) else {
        return Err(calc_err(
            "NF-CALC-007",
            format!("{path}.offset"),
            format!("yoy 缺上期期间 {prev_key}（当前 {cur_key}；补数据或调整 grain/offset）"),
        ));
    };
    let require_unique = e.get("require_unique_period").and_then(Value::as_bool).unwrap_or(false);
    if require_unique && (cur_rows.len() != 1 || prev_rows.len() != 1) {
        return Err(calc_err(
            "NF-CALC-007",
            path,
            format!(
                "yoy 重复期间：{cur_key} 有 {} 行、{prev_key} 有 {} 行（require_unique_period=true 要求每期恰 1 行；否则聚合多行）",
                cur_rows.len(),
                prev_rows.len()
            ),
        ));
    }
    let cur = eval_aggregate(metric, ctx, Some(cur_rows), &format!("{path}.metric"), st, Some(cur_key))?;
    let prev = eval_aggregate(metric, ctx, Some(prev_rows), &format!("{path}.metric"), st, Some(prev_key.as_str()))?;
    let (cs, ce) = period_bounds(cur_key, grain).unwrap_or_default();
    let (ps, pe) = period_bounds(&prev_key, grain).unwrap_or_default();
    st.time = json!({
        "column": tcol, "grain": grain, "offset": offset, "require_unique_period": require_unique,
        "current": {"key": cur_key, "start": cs, "end": ce, "rows": cur_rows.len()},
        "previous": {"key": prev_key, "start": ps, "end": pe, "rows": prev_rows.len()},
    });
    let diff = cur.sub(&prev);
    guard_big(&diff.num, path)?;
    diff.div(&prev).ok_or_else(|| calc_err("NF-CALC-006", format!("{path}.metric"), "yoy 上期指标值为 0（不静默输出 0）"))
}

// ============================================================ node / trace build

fn merge_history(prev: &[Value], entry: &Value) -> Vec<Value> {
    let mut out: Vec<Value> = Vec::new();
    if let Some(cd) = entry["computed_digest"].as_str() {
        for h in prev {
            if h["computed_digest"].as_str() != Some(cd) {
                out.push(h.clone());
            }
        }
    }
    out.push(entry.clone());
    if out.len() > MAX_HISTORY {
        let start = out.len() - MAX_HISTORY;
        out = out[start..].to_vec();
    }
    out
}

fn node_id(slot: &str, name: &str, formula: &Value) -> Result<String, CoreError> {
    let d = digest_value(&json!({
        "schema": "nf-computed-number-id/1", "slot": slot, "name": name, "formula": formula,
    }))
    .map_err(|e| calc_err("NF-CALC-013", "$.formula", e.message))?;
    Ok(format!("num_{}", &d[..16]))
}

fn build_dependencies(st: &EvalState, formula: &Value, rows_scanned: usize) -> Value {
    let columns: Vec<String> = st.roles.keys().cloned().collect();
    let root_where = formula.get("where").cloned().unwrap_or(Value::Null);
    let null_rows: u64 = st.aggregates.iter().map(|a| a["null_rows"].as_u64().unwrap_or(0)).sum();
    json!({
        "columns": columns,
        "where": root_where,
        "rows_scanned": rows_scanned,
        "rows_used": st.used_rows.len(),
        "null_rows": null_rows,
        "aggregates": st.aggregates,
        "filters": st.filters,
        "time": st.time,
    })
}

fn trace_columns(ctx: &DatasetCtx, st: &EvalState) -> Vec<Value> {
    let mut out = Vec::new();
    for (name, roles) in &st.roles {
        let ty = find_col(&ctx.columns, name).map(|c| c.ty.clone()).unwrap_or_else(|| "string".to_string());
        let rv: Vec<String> = roles.iter().cloned().collect();
        out.push(json!({"name": name, "type": ty, "roles": rv}));
    }
    out
}

/// 求值并生成 node + trace（输入 formula 已 normalize/schema/semantic 通过）。
fn evaluate_normalized(
    ctx: &DatasetCtx,
    formula: &Value,
    prec: &Prec,
    name: &str,
    description: Option<&str>,
    prev_history: &[Value],
) -> Result<(Value, Value), CoreError> {
    let issues = semantic_issues(formula, &ctx.columns);
    if let Some(first) = issues.first() {
        return Err(err_of_issue(first));
    }
    let mut st = EvalState::new();
    let rat = eval_expr(formula, ctx, None, "$.formula", &mut st)?;
    let op = formula["op"].as_str().unwrap_or("");
    let (value, display, unit) = finalize(&rat, prec, op)?;
    // V6-27：可选 formula.quantity={unit,locale} → 同一 canonical value/precision 交给 nf-quantity/1 同源 display；
    // 无该配置时 value/display/digest 完全沿用旧行为（向后兼容）。
    let quantity_node: Option<Value> = match formula.get("quantity") {
        Some(Value::Object(_)) => {
            let unit_q = formula["quantity"]["unit"].as_str().unwrap_or("");
            let locale_q = formula["quantity"]["locale"].as_str().unwrap_or("");
            let qn = crate::quantity::build_quantity(
                &json!(value),
                &json!(unit_q),
                Some(&json!({"decimals": prec.decimals, "rounding": rounding_name(prec.rounding), "scale": prec.scale})),
                &json!(locale_q),
                None,
            )?;
            Some(qn)
        }
        _ => None,
    };
    let display_final = match &quantity_node {
        Some(qn) => qn["display"].as_str().unwrap_or("").to_string(),
        None => display.clone(),
    };
    let formula_digest = digest_value(&json!({"schema": "nf-computed-number-formula/1", "formula": formula}))
        .map_err(|e| calc_err("NF-CALC-013", "$.formula", e.message))?;
    let value_digest = match &quantity_node {
        Some(qn) => digest_value(&json!({
            "schema": "nf-computed-number-value/2", "value": value, "unit": unit,
            "precision": prec.to_value(), "quantity_id": qn["id"], "quantity_value_digest": qn["value_digest"],
            "dimension": qn["dimension"],
        }))
        .map_err(|e| calc_err("NF-CALC-013", "$.result", e.message))?,
        None => digest_value(&json!({
            "schema": "nf-computed-number-value/1", "value": value, "display": display, "unit": unit, "precision": prec.to_value(),
        }))
        .map_err(|e| calc_err("NF-CALC-013", "$.result", e.message))?,
    };
    let dataset_digest = ctx.ds["dataset_digest"].as_str().unwrap_or("").to_string();
    let contract_digest = ctx.ds["contract_digest"].as_str().unwrap_or("").to_string();
    let schema_digest = ctx.ds["schema_digest"].as_str().unwrap_or("").to_string();
    let rows_digest = ctx.ds["rows_digest"].as_str().unwrap_or("").to_string();
    let computed_digest = digest_value(&json!({
        "schema": "nf-computed-number-digest/1",
        "formula_digest": formula_digest, "dataset_digest": dataset_digest,
        "contract_digest": contract_digest, "value_digest": value_digest,
    }))
    .map_err(|e| calc_err("NF-CALC-013", "$.computed_digest", e.message))?;
    let id = node_id(&ctx.slot, name, formula)?;
    let dependencies = build_dependencies(&st, formula, ctx.ds["rows"].as_array().map(|a| a.len()).unwrap_or(0));
    let ftext = formula_text(formula);
    let result = match &quantity_node {
        Some(qn) => json!({"value": value, "display": display_final, "unit": qn["unit"], "locale": qn["locale"]}),
        None => json!({"value": value, "display": display}),
    };

    let mut trace = json!({
        "schema": TRACE_VALUE,
        "node_id": id,
        "name": name,
        "slot": ctx.slot,
        "formula": formula,
        "formula_text": ftext,
        "formula_digest": formula_digest,
        "dataset": {
            "dataset_id": ctx.dataset_id,
            "dataset_digest": dataset_digest,
            "contract_id": ctx.ds["contract_id"],
            "contract_version": ctx.ds["contract_version"],
            "contract_digest": contract_digest,
            "schema_digest": schema_digest,
            "rows_digest": rows_digest,
            "row_count": ctx.ds["row_count"],
            "source_digest": ctx.ds["source_digest"],
            "slot": ctx.slot,
        },
        "contract": {
            "id": ctx.ds["contract_id"],
            "version": ctx.ds["contract_version"],
            "contract_digest": contract_digest,
            "schema_digest": schema_digest,
        },
        "columns": trace_columns(ctx, &st),
        "filters": st.filters,
        "aggregates": st.aggregates,
        "time": st.time,
        "rows_scanned": ctx.ds["rows"].as_array().map(|a| a.len()).unwrap_or(0),
        "rows_used": st.used_rows.len(),
        "null_rows": dependencies["null_rows"],
        "result": result,
        "unit": unit,
        "precision": prec.to_value(),
        "value_digest": value_digest,
        "computed_digest": computed_digest,
    });
    if let Some(qn) = &quantity_node {
        trace["quantity"] = qn.clone();
    }
    let trace_digest = digest_value(&trace).map_err(|e| calc_err("NF-CALC-013", "$.trace", e.message))?;
    trace["trace_digest"] = json!(trace_digest);
    ensure_schema(TRACE_SCHEMA, &trace)?;

    let entry = json!({
        "computed_digest": computed_digest, "value_digest": value_digest,
        "dataset_id": ctx.dataset_id, "dataset_digest": dataset_digest,
        "value": value, "display": display_final, "trace_digest": trace_digest,
    });
    let history = merge_history(prev_history, &entry);

    let mut node = json!({
        "schema": NODE_VALUE,
        "id": id,
        "name": name,
        "slot": ctx.slot,
        "dataset_id": ctx.dataset_id,
        "dataset_digest": dataset_digest,
        "contract_digest": contract_digest,
        "schema_digest": schema_digest,
        "rows_digest": rows_digest,
        "formula": formula,
        "formula_text": ftext,
        "precision": prec.to_value(),
        "unit": unit,
        "recomputable": true,
        "result": result,
        "dependencies": dependencies,
        "formula_digest": formula_digest,
        "value_digest": value_digest,
        "computed_digest": computed_digest,
        "trace_digest": trace_digest,
        "history": history,
    });
    if let Some(qn) = &quantity_node {
        node["quantity"] = qn.clone();
    }
    if let Some(d) = description {
        if !d.is_empty() {
            node["description"] = json!(d);
        }
    }
    ensure_schema(NODE_SCHEMA, &node)?;
    Ok((node, trace))
}

/// 从原始 formula 输入走完整流程：normalize → complexity → schema → semantic → eval。
fn prepare_and_evaluate(
    ctx: Option<&DatasetCtx>,
    formula_in: &Value,
    name: &str,
    description: Option<&str>,
    prev_history: &[Value],
) -> Result<(Value, Value, Value), CoreError> {
    let mut formula = formula_in.clone();
    let prec = normalize_precision(&mut formula)?;
    check_complexity(&formula)?;
    if let Some(first) = validate_def(NODE_SCHEMA, "formula", &formula).first() {
        return Err(calc_err(
            "NF-CALC-001",
            formula_path(&first.path),
            format!("formula 结构不合法：{}", first.message),
        ));
    }
    let Some(ctx) = ctx else {
        return Err(calc_err("NF-CALC-009", "$.root", "求值需要可用的数据集上下文（root + slot/dataset_id）"));
    };
    let (node, trace) = evaluate_normalized(ctx, &formula, &prec, name, description, prev_history)?;
    Ok((formula, node, trace))
}

// ============================================================ slot recompute (V6-22 integration)

#[derive(Clone, Debug)]
pub(crate) struct NodeUpdate {
    pub id: String,
    pub node: Value,
    pub trace: Value,
    pub node_path: String,
    pub trace_path: String,
}

#[derive(Clone, Debug)]
pub(crate) struct SlotRecompute {
    pub entries: Vec<Value>,
    pub issues: Vec<Value>,
    pub updates: Vec<NodeUpdate>,
    pub all_ok: bool,
}

impl SlotRecompute {
    pub(crate) fn empty() -> Self {
        SlotRecompute { entries: Vec::new(), issues: Vec::new(), updates: Vec::new(), all_ok: true }
    }
}

pub(crate) fn slot_has_nodes(root: &Path, slot: &str) -> bool {
    load_nodes_for_slot(root, slot).iter().any(|_| true)
}

fn load_nodes_for_slot(root: &Path, slot: &str) -> Vec<Value> {
    let mut out: Vec<Value> = Vec::new();
    for p in sorted_json_files(&root.join(NODE_DIR)) {
        if let Some(doc) = read_json_file(&p) {
            if doc["slot"].as_str() == Some(slot) && validate(NODE_SCHEMA, &doc).is_empty() {
                out.push(doc);
            }
        }
    }
    out.sort_by(|a, b| a["id"].as_str().unwrap_or("").cmp(b["id"].as_str().unwrap_or("")));
    out
}

/// 用指定数据集重算槽位里全部 computed-number 节点（只读；不改文件）。返回 entries（给 reassemble/swap）、
/// issues（NF-CALC，path 前缀 computed.<id>）与待落盘的新 node/trace 更新。
pub(crate) fn recompute_slot(root: &Path, slot: &str, dataset_id: &str) -> Result<SlotRecompute, CoreError> {
    let nodes = load_nodes_for_slot(root, slot);
    let mut out = SlotRecompute::empty();
    if nodes.is_empty() {
        return Ok(out);
    }
    let ctx = load_ctx(root, dataset_id)?;
    for node in nodes {
        let id = node["id"].as_str().unwrap_or("").to_string();
        let name = node["name"].as_str().unwrap_or("").to_string();
        let formula = node["formula"].clone();
        let description = node.get("description").and_then(Value::as_str).map(str::to_string);
        let prev_history: Vec<Value> = node["history"].as_array().cloned().unwrap_or_default();
        let r = prepare_and_evaluate(Some(&ctx), &formula, &name, description.as_deref(), &prev_history);
        match r {
            Ok((_, new_node, trace)) => {
                let trace_digest = new_node["trace_digest"].clone();
                out.entries.push(json!({
                    "id": id, "name": name, "ok": true,
                    "result": new_node["result"].clone(),
                    "value": new_node["result"]["value"], "display": new_node["result"]["display"],
                    "value_digest": new_node["value_digest"].clone(),
                    "formula_digest": new_node["formula_digest"].clone(),
                    "computed_digest": new_node["computed_digest"].clone(),
                    "dataset_digest": new_node["dataset_digest"].clone(),
                    "trace_digest": trace_digest,
                    "error": Value::Null,
                }));
                let cd = new_node["computed_digest"].as_str().unwrap_or("").to_string();
                out.updates.push(NodeUpdate {
                    id: id.clone(),
                    node: new_node,
                    trace,
                    node_path: format!("{NODE_DIR}/{id}.json"),
                    trace_path: format!("{TRACE_DIR}/{id}-{cd}.json"),
                });
            }
            Err(e) => {
                out.all_ok = false;
                let path = e.path.clone().unwrap_or_else(|| "$.formula".to_string());
                let errval = json!({"code": e.code, "path": path, "message": e.message, "fix": e.fix});
                out.entries.push(json!({
                    "id": id, "name": name, "ok": false,
                    "result": Value::Null, "value": Value::Null, "display": Value::Null,
                    "value_digest": Value::Null,
                    "formula_digest": node["formula_digest"].clone(),
                    "computed_digest": Value::Null,
                    "dataset_digest": ctx.ds["dataset_digest"].clone(),
                    "trace_digest": Value::Null,
                    "error": errval,
                }));
                out.issues.push(calc_issue(
                    &e.code,
                    format!("computed.{id}.{}", path.trim_start_matches("$.")),
                    e.message.clone(),
                ));
            }
        }
    }
    Ok(out)
}

/// 把重算成功的 node/trace 落盘（旧 computed_digest 的快照不删不改）。
pub(crate) fn persist_updates(root: &Path, updates: &[NodeUpdate]) -> Result<(), CoreError> {
    for up in updates {
        let trace_text = serde_json::to_string(&up.trace).map_err(|e| calc_err("NF-CALC-013", "$.trace", e.to_string()))?;
        let node_text = serde_json::to_string(&up.node).map_err(|e| calc_err("NF-CALC-013", "$.node", e.to_string()))?;
        write_text_atomic(&root.join(&up.trace_path), &trace_text)?;
        write_text_atomic(&root.join(&up.node_path), &node_text)?;
    }
    Ok(())
}

/// V6-24：用给定数据集上下文重算单个已保存节点（只读；不落盘）。返回 (new_node, trace)。
/// 只被数据陈旧标记的 recompute 对 stale 节点逐个调用（fresh 节点不动）。
pub(crate) fn evaluate_node_for_ctx(ctx: &DatasetCtx, node: &Value) -> Result<(Value, Value), CoreError> {
    let name = node["name"].as_str().unwrap_or("").to_string();
    let desc = node.get("description").and_then(Value::as_str).map(str::to_string);
    let prev_history: Vec<Value> = node["history"].as_array().cloned().unwrap_or_default();
    let (_, new_node, trace) = prepare_and_evaluate(Some(ctx), &node["formula"], &name, desc.as_deref(), &prev_history)?;
    Ok((new_node, trace))
}

// ============================================================ ops: helpers

fn formula_from_req(req: &Value) -> Result<(Value, Option<String>, Option<String>, Option<String>), CoreError> {
    // returns (formula, name, slot, description)
    if let Some(node) = req.get("node").filter(|v| v.is_object()) {
        let formula = node.get("formula").cloned().ok_or_else(|| usage("node 缺 formula"))?;
        let name = node.get("name").and_then(Value::as_str).map(str::to_string);
        let slot = node.get("slot").and_then(Value::as_str).map(str::to_string);
        let desc = node.get("description").and_then(Value::as_str).map(str::to_string);
        return Ok((formula, name, slot, desc));
    }
    let formula = req_value(req, "formula")?.clone();
    Ok((
        formula,
        opt_str(req, "name")?.map(str::to_string),
        opt_str(req, "slot")?.map(str::to_string),
        opt_str(req, "description")?.map(str::to_string),
    ))
}

fn node_path(root: &Path, id: &str) -> PathBuf {
    root.join(NODE_DIR).join(format!("{id}.json"))
}

fn trace_path(root: &Path, id: &str, computed_digest: &str) -> PathBuf {
    root.join(TRACE_DIR).join(format!("{id}-{computed_digest}.json"))
}

fn load_saved_node(root: &Path, id: &str) -> Result<Value, CoreError> {
    if !valid_num_id(id) {
        return Err(calc_err("NF-CALC-012", "$.id", format!("数字节点 id 非法：{id:?}（应为 num_<16位小写字母数字>）")));
    }
    let p = node_path(root, id);
    let Some(doc) = read_json_file(&p) else {
        return Err(calc_err("NF-CALC-012", "$.id", format!("可复算数字节点 {id} 不存在（path={}）", p.display())));
    };
    if let Some(first) = validate(NODE_SCHEMA, &doc).first() {
        return Err(calc_err("NF-CALC-012", "$.node", format!("节点 {id} 未过 schema：{}（path={}）", first.message, first.path)));
    }
    Ok(doc)
}

// ============================================================ ops: validate / eval / show / list / trace

pub fn number_validate_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let (formula_in, nname, nslot, _ndesc) = formula_from_req(req)?;
    let name = opt_str(req, "name")?.map(str::to_string).or(nname).unwrap_or_else(|| "computed-number".to_string());
    let mut issues: Vec<Value> = Vec::new();
    let mut formula = formula_in.clone();
    let mut formula_structurally_ok = false;
    let mut prec: Option<Prec> = None;
    match normalize_precision(&mut formula) {
        Ok(p) => prec = Some(p),
        Err(e) => issues.push(err_to_issue(&e)),
    }
    if issues.is_empty() {
        if let Err(e) = check_complexity(&formula) {
            issues.push(err_to_issue(&e));
        }
    }
    if issues.is_empty() {
        let schema_issues = validate_def(NODE_SCHEMA, "formula", &formula);
        if schema_issues.is_empty() {
            formula_structurally_ok = true;
        } else {
            for i in &schema_issues {
                issues.push(calc_issue("NF-CALC-001", formula_path(&i.path), format!("formula 结构不合法：{}", i.message)));
            }
        }
    }
    let mut ctx_opt: Option<DatasetCtx> = None;
    if issues.is_empty() {
        if let Some(root_s) = opt_str(req, "root")?.filter(|s| !s.is_empty()) {
            let root = PathBuf::from(root_s.replace('\\', "/"));
            if let Ok(id) = resolve_target_dataset(&root, req) {
                match load_ctx(&root, &id) {
                    Ok(ctx) => ctx_opt = Some(ctx),
                    Err(e) => issues.push(err_to_issue(&e)),
                }
            }
        }
    }
    if issues.is_empty() {
        if let Some(ctx) = &ctx_opt {
            issues.extend(semantic_issues(&formula, &ctx.columns));
        }
    }
    let mut formula_digest = Value::Null;
    let mut ftext = Value::Null;
    let mut unit = Value::Null;
    let mut idv = Value::Null;
    let mut ds_digest = Value::Null;
    let mut cd_digest = Value::Null;
    let mut result = Value::Null;
    let mut evaluated = false;
    if formula_structurally_ok && prec.is_some() {
        let p = prec.clone().unwrap();
        formula_digest = json!(digest_value(&json!({"schema": "nf-computed-number-formula/1", "formula": formula}))
            .map_err(|e| calc_err("NF-CALC-013", "$.formula", e.message))?);
        ftext = json!(formula_text(&formula));
        if issues.is_empty() {
            if let Some(ctx) = &ctx_opt {
                let r = prepare_and_evaluate(Some(ctx), &formula_in, &name, None, &[]);
                match r {
                    Ok((_, node, _)) => {
                        evaluated = true;
                        unit = node["unit"].clone();
                        idv = node["id"].clone();
                        ds_digest = node["dataset_digest"].clone();
                        cd_digest = node["contract_digest"].clone();
                        result = node["result"].clone();
                    }
                    Err(e) => issues.push(err_to_issue(&e)),
                }
            } else {
                unit = json!(unit_of(formula["op"].as_str().unwrap_or(""), &p));
            }
        }
    }
    let error_count = issues.len();
    let out = json!({
        "schema": CHECK_VALUE,
        "valid": error_count == 0,
        "evaluated": evaluated,
        "issues": issues,
        "error_count": error_count,
        "formula_digest": formula_digest,
        "formula_text": ftext,
        "precision": prec.map(|p| p.to_value()).unwrap_or(Value::Null),
        "unit": unit,
        "normalized_formula": if formula_structurally_ok { json!(formula) } else { Value::Null },
        "id": idv,
        "dataset_digest": ds_digest,
        "contract_digest": cd_digest,
        "result": result,
    });
    ensure_schema(CHECK_SCHEMA, &out)?;
    Ok((0, out))
}

pub fn number_eval_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let root = root_of(req)?;
    require_root_dir(&root)?;
    let (formula_in, nname, nslot, ndesc) = formula_from_req(req)?;
    let name = opt_str(req, "name")?.map(str::to_string).or(nname).unwrap_or_else(|| "computed-number".to_string());
    let description = opt_str(req, "description")?.map(str::to_string).or(ndesc);
    let _ = nslot;
    let dataset_id = resolve_target_dataset(&root, req)?;
    let ctx = load_ctx(&root, &dataset_id)?;
    let (_, node, trace) = prepare_and_evaluate(Some(&ctx), &formula_in, &name, description.as_deref(), &[])?;
    let out = json!({
        "schema": EVAL_VALUE, "ok": true, "node": node, "trace": trace,
        "trace_digest": node["trace_digest"],
    });
    ensure_schema(EVAL_SCHEMA, &out)?;
    Ok((0, out))
}

pub fn number_show_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let root = root_of(req)?;
    require_root_dir(&root)?;
    let id = req_str(req, "id")?;
    if !valid_num_id(id) {
        return Err(calc_err("NF-CALC-012", "$.id", format!("数字节点 id 非法：{id:?}")));
    }
    let rel = format!("{NODE_DIR}/{id}.json");
    let p = root.join(&rel);
    if !p.is_file() {
        return Ok((0, json!({
            "schema": "nf-computed-number-show/1", "found": false, "id": id, "node": Value::Null,
            "path": Value::Null, "stale": Value::Null, "slot_dataset_digest": Value::Null, "issues": [],
        })));
    }
    let Some(doc) = read_json_file(&p) else {
        return Ok((0, json!({
            "schema": "nf-computed-number-show/1", "found": true, "id": id, "node": Value::Null,
            "path": rel, "stale": Value::Null, "slot_dataset_digest": Value::Null,
            "issues": [calc_issue("NF-CALC-012", "$", "节点文件不可解析或损坏")],
        })));
    };
    let mut stale = Value::Null;
    let mut slot_ds = Value::Null;
    if let Some(slot) = doc["slot"].as_str() {
        if let Some(s) = load_slot_file(&root, slot)? {
            slot_ds = s["dataset_digest"].clone();
            stale = json!(slot_ds.as_str() != doc["dataset_digest"].as_str());
        }
    }
    let out = json!({
        "schema": "nf-computed-number-show/1", "found": true, "id": id, "node": doc,
        "path": rel, "stale": stale, "slot_dataset_digest": slot_ds,
        "issues": if validate(NODE_SCHEMA, &doc).is_empty() { json!([]) } else { json!([calc_issue("NF-CALC-012", "$", "节点未过 nf-computed-number/1 schema")]) },
    });
    Ok((0, out))
}

pub fn number_list_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let root = root_of(req)?;
    require_root_dir(&root)?;
    let slot_filter = opt_str(req, "slot")?.filter(|s| !s.is_empty());
    let mut nodes: Vec<Value> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    for p in sorted_json_files(&root.join(NODE_DIR)) {
        let rel = p.strip_prefix(&root).map(|x| x.to_string_lossy().replace('\\', "/")).unwrap_or_default();
        let Some(doc) = read_json_file(&p) else {
            invalid.push(json!({"path": rel, "code": "NF-CALC-012", "message": "节点文件不可解析"}));
            continue;
        };
        if let Some(first) = validate(NODE_SCHEMA, &doc).first() {
            invalid.push(json!({"path": rel, "code": "NF-CALC-012", "message": format!("节点未过 schema：{}", first.message)}));
            continue;
        }
        if let Some(sf) = slot_filter {
            if doc["slot"].as_str() != Some(sf) {
                continue;
            }
        }
        let mut stale = Value::Null;
        if let Some(slot) = doc["slot"].as_str() {
            if let Some(s) = load_slot_file(&root, slot)? {
                stale = json!(s["dataset_digest"].as_str() != doc["dataset_digest"].as_str());
            }
        }
        nodes.push(json!({
            "id": doc["id"], "name": doc["name"], "slot": doc["slot"],
            "dataset_id": doc["dataset_id"], "dataset_digest": doc["dataset_digest"],
            "result": doc["result"], "formula_text": doc["formula_text"],
            "formula_digest": doc["formula_digest"], "value_digest": doc["value_digest"],
            "computed_digest": doc["computed_digest"], "stale": stale, "path": rel,
        }));
    }
    let count = nodes.len();
    Ok((0, json!({
        "schema": "nf-computed-number-list/1", "root": root.display().to_string(),
        "count": count, "nodes": nodes, "invalid": invalid,
    })))
}

pub fn number_trace_op(req: &Value) -> Result<(i32, Value), CoreError> {
    let root = root_of(req)?;
    require_root_dir(&root)?;
    let id = req_str(req, "id")?;
    if !valid_num_id(id) {
        return Err(calc_err("NF-CALC-012", "$.id", format!("数字节点 id 非法：{id:?}")));
    }
    let node = load_saved_node(&root, id)?;
    let sel_cd = opt_str(req, "computed_digest")?.filter(|s| !s.is_empty()).map(str::to_string);
    let sel_vd = opt_str(req, "value_digest")?.filter(|s| !s.is_empty()).map(str::to_string);
    let target_cd: Option<String> = if let Some(cd) = sel_cd {
        Some(cd.to_string())
    } else if let Some(vd) = sel_vd {
        let history = node["history"].as_array().cloned().unwrap_or_default();
        let found = history.iter().rev().find(|h| h["value_digest"].as_str() == Some(vd.as_str()))
            .and_then(|h| h["computed_digest"].as_str().map(str::to_string));
        match found {
            Some(cd) => Some(cd),
            None => return Err(calc_err("NF-CALC-012", "$.value_digest", format!("节点 {id} 的 history 中没有 value_digest={vd} 的快照"))),
        }
    } else {
        node["computed_digest"].as_str().map(str::to_string)
    };
    let Some(cd) = target_cd else {
        return Err(calc_err("NF-CALC-012", "$.computed_digest", format!("节点 {id} 缺 computed_digest")));
    };
    if cd.len() != 64 || !cd.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b)) {
        return Err(calc_err("NF-CALC-012", "$.computed_digest", "computed_digest 必须是 64 位小写 hex"));
    }
    let p = trace_path(&root, id, &cd);
    let Some(trace) = read_json_file(&p) else {
        return Err(calc_err("NF-CALC-012", "$.computed_digest", format!("回溯快照不存在：{cd}（path={}）", p.display())));
    };
    if let Some(first) = validate(TRACE_SCHEMA, &trace).first() {
        return Err(calc_err("NF-CALC-012", "$.trace", format!("回溯快照未过 schema：{}（path={}）", first.message, first.path)));
    }
    // 不可变证据：复算 trace_digest
    let mut body = trace.clone();
    if let Some(o) = body.as_object_mut() {
        o.remove("trace_digest");
    }
    let want = digest_value(&body).map_err(|e| calc_err("NF-CALC-013", "$.trace", e.message))?;
    if trace["trace_digest"].as_str() != Some(want.as_str()) {
        return Err(calc_err("NF-CALC-012", "$.trace_digest", "回溯快照 trace_digest 复算不符（快照被改）"));
    }
    Ok((0, trace))
}

// ============================================================ ops: save

pub fn number_save_op(req: &Value) -> Result<(i32, Value), CoreError> {
    require_confirm(req)?;
    let root = root_of(req)?;
    require_root_dir(&root)?;
    let at = opt_str(req, "at")?.filter(|s| !s.is_empty()).map(str::to_string).unwrap_or_else(now_iso);
    let by = opt_str(req, "by")?.filter(|s| !s.is_empty()).map(str::to_string).unwrap_or_else(|| "local-user".to_string());
    let (formula_in, nname, nslot, ndesc) = formula_from_req(req)?;
    let name = opt_str(req, "name")?.map(str::to_string).or(nname).unwrap_or_else(|| "computed-number".to_string());
    let description = opt_str(req, "description")?.map(str::to_string).or(ndesc);
    let _ = nslot;
    let dataset_id = resolve_target_dataset(&root, req)?;
    let ctx = load_ctx(&root, &dataset_id)?;

    // 第一遍求值得到 id/digests；随后读取旧节点 history 并把当前快照并入再落盘。
    let (formula, node0, trace) = prepare_and_evaluate(Some(&ctx), &formula_in, &name, description.as_deref(), &[])?;
    let id = node0["id"].as_str().unwrap_or("").to_string();
    let np = node_path(&root, &id);
    let existing = read_json_file(&np).filter(|d| validate(NODE_SCHEMA, d).is_empty());
    let prev_history: Vec<Value> = existing.as_ref().and_then(|d| d["history"].as_array().cloned()).unwrap_or_default();
    let entry = json!({
        "computed_digest": node0["computed_digest"], "value_digest": node0["value_digest"],
        "dataset_id": node0["dataset_id"], "dataset_digest": node0["dataset_digest"],
        "value": node0["result"]["value"], "display": node0["result"]["display"],
        "trace_digest": node0["trace_digest"],
    });
    let mut node = node0.clone();
    node["history"] = json!(merge_history(&prev_history, &entry));
    ensure_schema(NODE_SCHEMA, &node)?;
    let temp_formula_ok = formula.get("op").is_some();
    let _ = temp_formula_ok;
    let already = existing.as_ref().map(|e| *e == node).unwrap_or(false);
    let rel = format!("{NODE_DIR}/{id}.json");
    let cd = node["computed_digest"].as_str().unwrap_or("").to_string();
    let tp = trace_path(&root, &id, &cd);
    if !already {
        write_text_atomic(&np, &serde_json::to_string(&node).map_err(|e| calc_err("NF-CALC-013", "$.node", e.to_string()))?)?;
        write_text_atomic(&tp, &serde_json::to_string(&trace).map_err(|e| calc_err("NF-CALC-013", "$.trace", e.to_string()))?)?;
    } else if !tp.is_file() {
        write_text_atomic(&tp, &serde_json::to_string(&trace).map_err(|e| calc_err("NF-CALC-013", "$.trace", e.to_string()))?)?;
    }
    let out = json!({
        "schema": OPERATION_VALUE, "action": "save", "ok": true, "already": already,
        "id": id, "name": name, "slot": ctx.slot,
        "dataset_id": node["dataset_id"], "dataset_digest": node["dataset_digest"],
        "contract_digest": node["contract_digest"],
        "formula_digest": node["formula_digest"], "value_digest": node["value_digest"],
        "computed_digest": node["computed_digest"], "trace_digest": node["trace_digest"],
        "result": node["result"], "path": rel, "at": at, "by": by, "warnings": [],
    });
    ensure_schema(OPERATION_SCHEMA, &out)?;
    Ok((0, out))
}

// ============================================================ ops: render (shared AST → md/html/docx)

fn esc_html(s: &str) -> String {
    s.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;").replace('"', "&quot;")
}

fn scan_placeholder_ids(md: &str) -> Result<Vec<String>, CoreError> {
    let mut ids: Vec<String> = Vec::new();
    let mut rest = md;
    while let Some(pos) = rest.find("{{") {
        let after = &rest[pos + 2..];
        let plen = if after.starts_with("num:") {
            4
        } else if after.starts_with("number:") {
            7
        } else {
            rest = &rest[pos + 2..];
            continue;
        };
        let Some(end) = after.find("}}") else {
            return Err(calc_err("NF-CALC-014", "$.markdown", "{{num:...}} 占位符未闭合（缺 }}）"));
        };
        let id = after[plen..end].trim().to_string();
        if !valid_num_id(&id) {
            return Err(calc_err("NF-CALC-014", "$.markdown", format!("占位符节点 id 非法：{id:?}（应为 num_<16位小写字母数字>）")));
        }
        if !ids.contains(&id) {
            ids.push(id);
        }
        rest = &after[end + 2..];
    }
    Ok(ids)
}

fn parse_inlines(line: &str, nodes: &BTreeMap<String, Value>) -> Result<Vec<Value>, CoreError> {
    let mut out: Vec<Value> = Vec::new();
    let mut rest = line;
    let mut buf = String::new();
    while let Some(pos) = rest.find("{{") {
        let after = &rest[pos + 2..];
        let plen = if after.starts_with("num:") {
            4
        } else if after.starts_with("number:") {
            7
        } else {
            buf.push_str(&rest[..pos + 2]);
            rest = &rest[pos + 2..];
            continue;
        };
        let Some(end) = after.find("}}") else {
            return Err(calc_err("NF-CALC-014", "$.markdown", "{{num:...}} 占位符未闭合（缺 }}）"));
        };
        let id = after[plen..end].trim().to_string();
        if !valid_num_id(&id) {
            return Err(calc_err("NF-CALC-014", "$.markdown", format!("占位符节点 id 非法：{id:?}")));
        }
        let Some(node) = nodes.get(&id) else {
            return Err(calc_err("NF-CALC-014", "$.markdown", format!("占位符引用未加载的数字节点：{id}")));
        };
        buf.push_str(&rest[..pos]);
        if !buf.is_empty() {
            out.push(json!({"type": "text", "text": buf.clone()}));
            buf.clear();
        }
        out.push(json!({
            "type": "computed_number", "node_id": id,
            "display": node["display"], "value": node["value"],
            "value_digest": node["value_digest"], "formula_digest": node["formula_digest"],
            "computed_digest": node["computed_digest"], "dataset_digest": node["dataset_digest"],
            "recomputable": true,
        }));
        rest = &after[end + 2..];
    }
    buf.push_str(rest);
    if !buf.is_empty() {
        out.push(json!({"type": "text", "text": buf}));
    }
    Ok(out)
}

fn inline_text(inl: &Value) -> String {
    match inl["type"].as_str().unwrap_or("") {
        "computed_number" => inl["display"].as_str().unwrap_or("").to_string(),
        _ => inl["text"].as_str().unwrap_or("").to_string(),
    }
}

fn render_doc_markdown(doc: &Value) -> String {
    let mut out = String::new();
    if let Some(blocks) = doc["blocks"].as_array() {
        for b in blocks {
            if let Some(inls) = b["inlines"].as_array() {
                for inl in inls {
                    out.push_str(&inline_text(inl));
                }
                out.push_str("\n\n");
            }
        }
    }
    out.trim_end().to_string() + "\n"
}

fn render_doc_html(doc: &Value) -> String {
    let title = doc["title"].as_str().unwrap_or("NF 可复算数字");
    let mut body = String::new();
    if let Some(blocks) = doc["blocks"].as_array() {
        for b in blocks {
            body.push_str("<p>");
            if let Some(inls) = b["inlines"].as_array() {
                for inl in inls {
                    match inl["type"].as_str().unwrap_or("") {
                        "computed_number" => {
                            body.push_str(&format!(
                                "<span class=\"nf-computed-number\" data-node-id=\"{}\" data-value=\"{}\" data-value-digest=\"{}\" data-formula-digest=\"{}\" data-computed-digest=\"{}\" data-recomputable=\"true\">{}</span>",
                                esc_html(inl["node_id"].as_str().unwrap_or("")),
                                esc_html(inl["value"].as_str().unwrap_or("")),
                                esc_html(inl["value_digest"].as_str().unwrap_or("")),
                                esc_html(inl["formula_digest"].as_str().unwrap_or("")),
                                esc_html(inl["computed_digest"].as_str().unwrap_or("")),
                                esc_html(inl["display"].as_str().unwrap_or("")),
                            ));
                        }
                        _ => body.push_str(&esc_html(inl["text"].as_str().unwrap_or(""))),
                    }
                }
            }
            body.push_str("</p>\n");
        }
    }
    format!(
        "<!DOCTYPE html>\n<html lang=\"zh-CN\">\n<head>\n<meta charset=\"utf-8\"/>\n<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\"/>\n<title>{}</title>\n</head>\n<body>\n<main>\n<h1>{}</h1>\n{}</main>\n</body>\n</html>\n",
        esc_html(title),
        esc_html(title),
        body
    )
}

pub fn number_render_op(req: &Value) -> Result<(i32, Value), CoreError> {
    require_confirm(req)?;
    let root = root_of(req)?;
    require_root_dir(&root)?;
    let out_dir_s = req_str(req, "out_dir")?;
    if out_dir_s.trim().is_empty() {
        return Err(usage("out_dir 不能为空"));
    }
    let markdown = req_str(req, "markdown")?;
    let title = opt_str(req, "title")?.filter(|s| !s.is_empty()).unwrap_or("NF 可复算数字").to_string();
    let formats: Vec<String> = match req.get("formats") {
        None | Some(Value::Null) => vec!["md".to_string(), "html".to_string(), "docx".to_string()],
        Some(Value::Array(a)) if !a.is_empty() => {
            let mut out: Vec<String> = Vec::new();
            for x in a {
                let f = x.as_str().unwrap_or("");
                if !matches!(f, "md" | "html" | "docx") {
                    return Err(calc_err("NF-CALC-014", "$.formats", format!("不支持的渲染格式 {f:?}（只允许 md/html/docx）")));
                }
                if !out.iter().any(|s| s == f) {
                    out.push(f.to_string());
                }
            }
            out
        }
        Some(_) => return Err(usage("formats 必须是非空数组（md/html/docx）")),
    };
    let ids = scan_placeholder_ids(markdown)?;
    if ids.is_empty() {
        return Err(calc_err("NF-CALC-014", "$.markdown", "markdown 中没有 {{num:<id>}} 占位符（可复算数字渲染至少引用一个节点）"));
    }
    let override_dataset = opt_str(req, "dataset_id")?.filter(|s| !s.is_empty()).map(str::to_string);
    let mut nodes_map: BTreeMap<String, Value> = BTreeMap::new();
    let mut computed: Vec<Value> = Vec::new();
    let mut override_ctx: Option<DatasetCtx> = None;
    for id in &ids {
        let saved = load_saved_node(&root, id)?;
        let used: Value = if let Some(dsid) = &override_dataset {
            if override_ctx.is_none() {
                override_ctx = Some(load_ctx(&root, dsid)?);
            }
            let ctx = override_ctx.as_ref().unwrap();
            if saved["contract_digest"].as_str() != ctx.ds["contract_digest"].as_str() {
                return Err(calc_err(
                    "NF-CALC-016",
                    "$.dataset_id",
                    format!("节点 {id} 的契约 {} 与目标数据集契约 {} 不一致（不跨契约复用结果）", saved["contract_digest"].as_str().unwrap_or(""), ctx.ds["contract_digest"].as_str().unwrap_or("")),
                ));
            }
            let name = saved["name"].as_str().unwrap_or("").to_string();
            let desc = saved.get("description").and_then(Value::as_str).map(str::to_string);
            let hist: Vec<Value> = saved["history"].as_array().cloned().unwrap_or_default();
            let (_, node, _) = prepare_and_evaluate(Some(ctx), &saved["formula"], &name, desc.as_deref(), &hist)?;
            node
        } else {
            // 无 dataset 覆盖：只允许读当前未过期的已保存结果（stale 必须报错，不渲染旧值冒充新值）
            let slot = saved["slot"].as_str().unwrap_or("");
            let Some(s) = load_slot_file(&root, slot)? else {
                return Err(calc_err("NF-CALC-009", "$.dataset_id", format!("节点 {id} 的槽位 {slot} 不存在（无法确认结果未过期）")));
            };
            if s["dataset_digest"].as_str() != saved["dataset_digest"].as_str() {
                return Err(calc_err(
                    "NF-CALC-009",
                    "$.dataset_id",
                    format!("节点 {id} 已过期（stale）：slot 当前 dataset_digest 与节点 {} 不一致；先重装配/换数据重算或传 dataset_id 重新求值", saved["dataset_digest"].as_str().unwrap_or("")),
                ));
            }
            saved.clone()
        };
        nodes_map.insert(
            id.clone(),
            json!({
                "display": used["result"]["display"], "value": used["result"]["value"],
                "value_digest": used["value_digest"], "formula_digest": used["formula_digest"],
                "computed_digest": used["computed_digest"], "dataset_digest": used["dataset_digest"],
                "name": used["name"],
            }),
        );
        let mut centry = json!({
            "id": id, "name": used["name"],
            "value": used["result"]["value"], "display": used["result"]["display"],
            "value_digest": used["value_digest"], "formula_digest": used["formula_digest"],
            "computed_digest": used["computed_digest"], "dataset_digest": used["dataset_digest"],
        });
        if let Some(qn) = used.get("quantity").filter(|v| v.is_object()) {
            centry["quantity"] = qn.clone();
        }
        computed.push(centry);
    }
    // 共享文档 AST：computed_number 是 inline 节点，三格式只读该节点的 display。
    let mut blocks: Vec<Value> = Vec::new();
    for line in markdown.split('\n') {
        if line.trim().is_empty() {
            continue;
        }
        blocks.push(json!({"type": "paragraph", "inlines": parse_inlines(line, &nodes_map)?}));
    }
    let doc = json!({"schema": "nf-computed-number-doc/1", "title": title, "blocks": blocks});
    let ast_digest = digest_value(&doc).map_err(|e| calc_err("NF-CALC-013", "$.ast", e.message))?;
    let md_out = render_doc_markdown(&doc);
    let html_out = render_doc_html(&doc);
    let dir = PathBuf::from(out_dir_s.replace('\\', "/"));
    fs::create_dir_all(&dir).map_err(|e| calc_err("NF-CALC-013", "$.out_dir", format!("创建输出目录失败：{}（{e}）", dir.display())))?;
    let mut files: Vec<Value> = Vec::new();
    let mut manifest_path: Value = Value::Null;
    for f in &formats {
        let (name, bytes): (&str, Vec<u8>) = match f.as_str() {
            "md" => ("result.md", md_out.clone().into_bytes()),
            "html" => ("result.html", html_out.clone().into_bytes()),
            "docx" => ("result.docx", crate::docx::build_docx(&md_out, &title)?),
            _ => unreachable!(),
        };
        fs::write(dir.join(name), &bytes).map_err(|e| calc_err("NF-CALC-013", "$.out_dir", format!("写 {name} 失败：{e}")))?;
        files.push(json!({"format": f, "name": name, "sha256": sha256_hex(&bytes), "bytes": bytes.len()}));
    }
    let mut manifest = json!({
        "schema": RENDER_VALUE, "ok": true, "title": title, "formats": formats,
        "out_dir": out_dir_s, "files": files, "computed": computed, "ast_digest": ast_digest,
        "manifest_path": manifest_path,
        // V6-24：记录模板原文，stale recompute 才能只重渲染受影响输出（旧 manifest 可无此字段）。
        "markdown": markdown,
    });
    if opt_bool(req, "manifest")? {
        let mp = dir.join("manifest.json");
        manifest["manifest_path"] = json!(mp.to_string_lossy().replace('\\', "/"));
        let text = serde_json::to_string_pretty(&manifest).map_err(|e| calc_err("NF-CALC-013", "$.manifest", e.to_string()))?;
        fs::write(&mp, format!("{text}\n")).map_err(|e| calc_err("NF-CALC-013", "$.manifest", format!("写 manifest 失败：{e}")))?;
        // V6-24：manifest 落在数据根内时登记输出文档 head（供 stale check 发现；根外渲染不登记）。
        crate::data_stale::register_render_head(&root, &dir, &title);
    }
    let out = manifest;
    ensure_schema(RENDER_SCHEMA, &out)?;
    Ok((0, out))
}
