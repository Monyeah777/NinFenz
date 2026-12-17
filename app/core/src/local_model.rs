//! V6-51 本地模型接入（nf-local-provider/1 · nf-local-check/1 · nf-local-run/1 · nf-local-run-list/1 · nf-local-run-verify/1）。
//!
//! - 配置（closed schema，存 <root>/local-providers/<id>.json）：mode=command（command+args+stdio JSON）或
//!   mode=ollama_http（仅 http://localhost / http://127.0.0.1 / http://[::1] 的本地 endpoint）；
//!   固定 network_policy=local_only；拒绝未知字段/密钥字段/远端 URL/非 localhost endpoint；config_digest 可复算。
//! - check：command 执行 <command> <args...> --version（缺 exe/超时/非零/空输出→fail-closed）；
//!   ollama_http GET /api/tags（连不上/非 2xx→unavailable 原因；模型未拉取→model_not_pulled）；
//!   核心代码只连本机 localhost，不发任何外部网络请求；command 子进程用 env_clear + env_allowlist。
//! - run：读取 V6-45 已存槽位任务 + V6-48 已存 context manifest（精确 context_text 与 context_digest，
//!   要求 task_id/task_digest 一致），把 {schema,provider_id,model,task,context{call_id,context_digest,context_text}}
//!   通过 stdio JSON 传给本地命令（stdout 须为 {\"output\": <槽位输出>, \"usage\"?: {...}}）或本地 Ollama /api/chat；
//!   输出经 V6-45 slot-task-submit 语义（output_schema / constraints / acceptance）以及 V6-49 evaluate_attached
//!   （挂接约束包）全部通过才写 <root>/local-runs/lr_<run_digest[:16]>.json；任一校验失败返回 NF-LMP-042 零写、不入稿。
//! - run 记录：provider_id/mode/model/config_digest/provider_card_id?/task_id/task_digest/context_call_id/
//!   context_digest/context_chars/output/output_digest/validation{valid,issues,checks}/status=accepted/usage/
//!   network{policy:local_only,transport,core_outbound:none}/at/by/reason/run_id/run_digest/duration_ms；
//!   run_digest=sha256(canonical(记录去掉 run_id/run_digest/duration_ms))；run_id=lr_<run_digest[:16]>。
//! - V6-54 最小接线：run 若显式给 reading_set_id 或任务已有 reading-set-attachments 指针，则 provider 调用前必须过
//!   reading-set-gate（allowed=true 且 task_id/task_digest 一致），否则 NF-LMP-047 零写、不调用 provider；通过时 run 记录带
//!   reading_set_id/reading_set_digest。没有显式/挂接读集的旧任务保持旧行为（如实偏差）。
//! - 写 op（local-provider-save / local-model-run）需 confirm=true + 非空 reason（capability edit + consent）；
//!   只读 op（local-provider-show/list、local-model-check/show/list/verify）零写 root。
//! - 诚实边界：command 子进程本身能做什麼不是 OS 级网络隔离；核心自身不发起外部网络请求，command 模式核心
//!   不打开任何 socket；Ollama 模式只解析 localhost/127.0.0.1/[::1] 并直接 TCP 连接。测试用死代理 env +
//!   本地 stub 证明应用路径不外发。未实机连接真实 Ollama 服务/模型时，check 返回 unavailable 原因。

use crate::canonical::{canonical_string_allow_float, sha256_hex};
use crate::error::{CoreError, OpOutcome};
use serde_json::{json, Map, Value};
use std::collections::BTreeSet;
use std::env;
use std::fs;
use std::io::{Read, Write};
use std::net::{SocketAddr, TcpStream, ToSocketAddrs};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::mpsc;
use std::thread;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

pub const PROVIDER_SCHEMA_NAME: &str = "nf-local-provider";
pub const PROVIDER_LIST_SCHEMA_NAME: &str = "nf-local-provider-list";
pub const CHECK_SCHEMA_NAME: &str = "nf-local-check";
pub const RUN_SCHEMA_NAME: &str = "nf-local-run";
pub const RUN_LIST_SCHEMA_NAME: &str = "nf-local-run-list";
pub const RUN_VERIFY_SCHEMA_NAME: &str = "nf-local-run-verify";

const PROVIDERS_DIR: &str = "local-providers";
const RUNS_DIR: &str = "local-runs";
const DEFAULT_TIMEOUT_MS: u64 = 30000;
const MAX_TIMEOUT_MS: u64 = 600000;
const MAX_ARGS: usize = 64;
const MAX_ARG_LEN: usize = 1000;
const MAX_ENV_ALLOWLIST: usize = 32;
const MAX_STDOUT_BYTES: usize = 4 * 1024 * 1024;
const MAX_STDERR_BYTES: usize = 64 * 1024;

fn err(code: &str, message: impl Into<String>) -> CoreError {
    CoreError::new(code).with_message(message)
}

fn err_at(code: &str, path: &str, message: impl Into<String>) -> CoreError {
    CoreError::new(code).with_message(message).at(path)
}

fn sv<'a>(v: &'a Value, k: &str) -> &'a str {
    v.get(k).and_then(Value::as_str).unwrap_or("")
}

fn dg(v: &Value) -> String {
    sha256_hex(canonical_string_allow_float(v).as_bytes())
}

fn now_iso() -> String {
    crate::runtime_variables::now_iso()
}

fn truncate_chars(s: &str, max: usize) -> String {
    let t: String = s.chars().take(max).collect();
    if s.chars().count() > max { format!("{t}…") } else { t }
}

fn snippet(bytes: &[u8]) -> String {
    let s = String::from_utf8_lossy(bytes);
    truncate_chars(s.trim(), 300)
}

fn self_check(schema: &str, value: &Value) -> Result<(), CoreError> {
    let issues = crate::schema::validate(schema, value);
    if let Some(i) = issues.first() {
        return Err(err("NF-LMP-050", format!("内部 schema 自检失败（{schema}）：{} @ {}", i.message, i.path)));
    }
    Ok(())
}

fn req_root(req: &Value) -> Result<PathBuf, CoreError> {
    let raw = req.get("root").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty())
        .ok_or_else(|| err_at("NF-LMP-001", "$.root", "缺必填字段 root（NF Studio 数据根）"))?;
    Ok(PathBuf::from(raw))
}

fn need_str(req: &Value, key: &str) -> Result<String, CoreError> {
    match req.get(key) {
        Some(Value::String(s)) if !s.trim().is_empty() => Ok(s.trim().to_string()),
        Some(Value::String(_)) => Err(err_at("NF-LMP-001", &format!("$.{key}"), format!("{key} 不能为空"))),
        Some(_) => Err(err_at("NF-LMP-001", &format!("$.{key}"), format!("{key} 必须是 string"))),
        None => Err(err_at("NF-LMP-001", &format!("$.{key}"), format!("缺必填字段 {key}"))),
    }
}

fn opt_str(req: &Value, key: &str) -> Result<Option<String>, CoreError> {
    match req.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(Value::String(s)) => Ok(Some(s.clone())),
        Some(_) => Err(err_at("NF-LMP-001", &format!("$.{key}"), format!("{key} 必须是 string"))),
    }
}

fn check_write_gate(req: &Value, op: &str) -> Result<(String, String), CoreError> {
    let confirm = req.get("confirm").and_then(Value::as_bool).unwrap_or(false);
    if !confirm {
        return Err(err_at("NF-LMP-031", "$.confirm", format!("{op} 被拒绝：缺少显式 confirm=true（CLI --confirm；MCP 还需 params._meta.consent=true + edit grant）；零写")));
    }
    let reason = req.get("reason").and_then(Value::as_str).map(str::trim).unwrap_or("").to_string();
    if reason.is_empty() {
        return Err(err_at("NF-LMP-033", "$.reason", format!("{op} 被拒绝：--reason 为空（写盘需显式原因）；零写")));
    }
    let by = req.get("by").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty()).unwrap_or("local").to_string();
    let at = opt_str(req, "at")?.map(|s| s.trim().to_string()).filter(|s| !s.is_empty()).unwrap_or_else(now_iso);
    Ok((by, at))
}

fn valid_id(s: &str) -> bool {
    let b = s.as_bytes();
    (2..=64).contains(&b.len()) && b[0].is_ascii_lowercase() && b.iter().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || *c == b'_' || *c == b'-')
}

fn looks_secret_name(k: &str) -> bool {
    let l = k.to_ascii_lowercase();
    ["key", "token", "secret", "password", "passwd", "credential", "auth", "cookie", "bearer", "session"].iter().any(|p| l.contains(p))
}

fn has_url_scheme(s: &str) -> bool {
    let l = s.to_ascii_lowercase();
    ["http://", "https://", "ws://", "wss://", "ftp://", "ssh://", "tcp://", "udp://", "file://", "socks5://"].iter().any(|p| l.contains(p))
}

fn atomic_write_json(path: &Path, value: &Value, code: &str) -> Result<(), CoreError> {
    let dir = path.parent().map(|p| p.to_path_buf()).unwrap_or_else(|| PathBuf::from("."));
    if let Err(e) = fs::create_dir_all(&dir) {
        return Err(err(code, format!("创建目录失败（{}）：{e}", dir.display())));
    }
    let bytes = canonical_string_allow_float(value).into_bytes();
    let nanos = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0);
    let tmp = dir.join(format!(".tmp-{}-{nanos}", std::process::id()));
    if let Err(e) = fs::write(&tmp, &bytes) {
        let _ = fs::remove_file(&tmp);
        return Err(err(code, format!("写临时文件失败：{e}")));
    }
    if let Err(e) = fs::rename(&tmp, path) {
        let _ = fs::remove_file(&tmp);
        return Err(err(code, format!("落盘失败（{}）：{e}", path.display())));
    }
    Ok(())
}

// ---------------------------------------------------------------- endpoint / config validation

#[derive(Clone, Debug)]
struct LocalEndpoint {
    host: String,
    port: u16,
    host_header: String,
}

fn parse_local_endpoint(raw: &str) -> Result<LocalEndpoint, String> {
    let s = raw.trim();
    let rest = s.strip_prefix("http://").ok_or_else(|| "endpoint 必须以 http:// 开头（仅允许本地 Ollama：http://localhost:<port> 或 http://127.0.0.1:<port>）".to_string())?;
    if rest.is_empty() || rest.contains('@') || rest.contains('?') || rest.contains('#') || rest.contains('\\') || rest.chars().any(|c| c.is_whitespace()) {
        return Err("endpoint 只能形如 http://localhost:<port> 或 http://127.0.0.1:<port>：不允许凭据/路径/查询/片段/空白".to_string());
    }
    let (authority, path) = match rest.find('/') {
        Some(i) => (&rest[..i], &rest[i..]),
        None => (rest, ""),
    };
    if !path.is_empty() && path != "/" {
        return Err("endpoint 不允许带路径（只能是主机的根地址，如 http://127.0.0.1:11434）".to_string());
    }
    if authority.is_empty() {
        return Err("endpoint 缺主机".to_string());
    }
    let (host, port) = if authority.starts_with('[') {
        let end = authority.find(']').ok_or_else(|| "endpoint IPv6 格式非法".to_string())?;
        let h = &authority[1..end];
        let tail = &authority[end + 1..];
        let p = if tail.is_empty() {
            11434u16
        } else {
            tail.strip_prefix(':').and_then(|x| x.parse::<u16>().ok()).ok_or_else(|| "endpoint 端口非法".to_string())?
        };
        (h.to_ascii_lowercase(), p)
    } else {
        match authority.rsplit_once(':') {
            Some((h, p)) => (h.to_ascii_lowercase(), p.parse::<u16>().map_err(|_| "endpoint 端口非法".to_string())?),
            None => (authority.to_ascii_lowercase(), 11434u16),
        }
    };
    if port == 0 {
        return Err("endpoint 端口必须在 1..=65535".to_string());
    }
    let allowed = host == "localhost" || host == "127.0.0.1" || host == "::1";
    if !allowed {
        return Err(format!("拒绝非 localhost endpoint 主机 {host}：仅允许 localhost / 127.0.0.1 / [::1]（本地模型接入不联网外部）"));
    }
    let host_header = if host.contains(':') { format!("[{host}]:{port}") } else { format!("{host}:{port}") };
    Ok(LocalEndpoint { host, port, host_header })
}

fn linked_card(root: &Path, id: &str) -> Result<Value, CoreError> {
    if !valid_id(id) {
        return Err(err_at("NF-LMP-002", "$.provider_card_id", format!("provider_card_id 非法：{id:?}（^[a-z][a-z0-9_-]{{1,63}}$）")));
    }
    let p = root.join("provider-cards").join(format!("{id}.json"));
    if !p.is_file() {
        return Err(err_at("NF-LMP-046", "$.provider_card_id", format!("provider_card_id {id} 不存在于 <root>/provider-cards/；先 nf provider save 保存能力卡，或去掉 provider_card_id")).with_fix("用 nf provider save 保存 kind=local/offline=true 的能力卡，或去掉 provider_card_id 不关联能力卡"));
    }
    let bytes = fs::read(&p).map_err(|e| err_at("NF-LMP-046", "$.provider_card_id", format!("provider 能力卡 {id} 读不到：{e}")))?;
    let card: Value = serde_json::from_slice(&bytes).map_err(|e| err_at("NF-LMP-046", "$.provider_card_id", format!("provider 能力卡 {id} 不是合法 JSON：{e}")))?;
    let ivs = crate::schema::validate("nf-provider-capability", &card);
    if let Some(i) = ivs.first() {
        return Err(err_at("NF-LMP-046", "$.provider_card_id", format!("关联的 provider 能力卡 {id} 不合 nf-provider-capability/1：{} @ {}", i.message, i.path)));
    }
    if sv(&card, "kind") != "local" || card.get("offline").and_then(Value::as_bool) != Some(true) {
        return Err(err_at("NF-LMP-046", "$.provider_card_id", format!("关联的能力卡 {id} 必须是 kind=local 且 offline=true（本地模型接入只接受本地能力卡）")));
    }
    let mut m = card.as_object().cloned().unwrap_or_default();
    m.remove("provider_digest");
    let calc = dg(&Value::Object(m));
    if sv(&card, "provider_digest") != calc {
        return Err(err_at("NF-LMP-046", "$.provider_card_id", format!("关联的能力卡 {id} 的 provider_digest 复算不符（被改/损坏）")).with_fix("不要手改 provider-cards/*.json；用 nf provider show 复核后重新保存"));
    }
    Ok(card)
}

fn normalize_config(raw: &Value, root: &Path) -> Result<Value, CoreError> {
    let obj = raw.as_object().ok_or_else(|| err_at("NF-LMP-002", "$.config", "本地 provider 配置必须是 JSON 对象"))?;
    let allowed = ["schema", "id", "name", "mode", "command", "args", "endpoint", "model", "timeout_ms", "env_allowlist", "network_policy", "provider_card_id", "config_digest"];
    for k in obj.keys() {
        if !allowed.contains(&k.as_str()) {
            if looks_secret_name(k) {
                return Err(err_at("NF-LMP-002", &format!("$.{k}"), format!("拒绝密钥/认证字段 {k}：nf-local-provider/1 不保存任何密钥/令牌/口令；需要传递非敏感环境变量只用 env_allowlist（且密钥类变量名同样拒绝）")));
            }
            return Err(err_at("NF-LMP-002", &format!("$.{k}"), format!("未知字段 {k}（nf-local-provider/1 closed schema；只允许 {}）", allowed.join("/"))));
        }
    }
    if let Some(sc) = obj.get("schema") {
        if sc.as_str() != Some("nf-local-provider/1") {
            return Err(err_at("NF-LMP-002", "$.schema", "schema 必须是 nf-local-provider/1"));
        }
    }
    let id = obj.get("id").and_then(Value::as_str).map(str::trim).unwrap_or("").to_string();
    if !valid_id(&id) {
        return Err(err_at("NF-LMP-002", "$.id", format!("id 非法：{id:?}（^[a-z][a-z0-9_-]{{1,63}}$）")));
    }
    let name = obj.get("name").and_then(Value::as_str).map(str::trim).unwrap_or("").to_string();
    if name.is_empty() || name.chars().count() > 120 {
        return Err(err_at("NF-LMP-002", "$.name", "name 必填且长度 1..=120"));
    }
    if has_url_scheme(&name) {
        return Err(err_at("NF-LMP-002", "$.name", "name 不得包含 URL（拒绝远端 URL）"));
    }
    let mode = obj.get("mode").and_then(Value::as_str).unwrap_or("").to_string();
    if mode != "command" && mode != "ollama_http" {
        return Err(err_at("NF-LMP-002", "$.mode", format!("mode 必须是 command 或 ollama_http（实际 {mode:?}）")));
    }
    let model = obj.get("model").and_then(Value::as_str).map(str::trim).unwrap_or("").to_string();
    if model.is_empty() || model.chars().count() > 120 {
        return Err(err_at("NF-LMP-002", "$.model", "model 必填且长度 1..=120（例如 fixture-stub / qwen2.5:3b）"));
    }
    if has_url_scheme(&model) {
        return Err(err_at("NF-LMP-002", "$.model", "model 不得包含 URL（拒绝远端 URL/模型下载地址）"));
    }
    let timeout_ms = match obj.get("timeout_ms") {
        None | Some(Value::Null) => DEFAULT_TIMEOUT_MS,
        Some(Value::Number(n)) => match n.as_u64() {
            Some(t) if (1..=MAX_TIMEOUT_MS).contains(&t) => t,
            _ => return Err(err_at("NF-LMP-002", "$.timeout_ms", format!("timeout_ms 必须是 1..={MAX_TIMEOUT_MS} 的整数"))),
        },
        Some(_) => return Err(err_at("NF-LMP-002", "$.timeout_ms", "timeout_ms 必须是 1..=600000 的整数")),
    };
    let network_policy = obj.get("network_policy").and_then(Value::as_str).unwrap_or("local_only").to_string();
    if network_policy != "local_only" {
        return Err(err_at("NF-LMP-002", "$.network_policy", "network_policy 只能是 local_only（本地模型接入不允许其他网络策略）"));
    }
    let mut env_allowlist: Vec<String> = Vec::new();
    if let Some(ev) = obj.get("env_allowlist") {
        let arr = ev.as_array().ok_or_else(|| err_at("NF-LMP-002", "$.env_allowlist", "env_allowlist 必须是字符串数组"))?;
        if arr.len() > MAX_ENV_ALLOWLIST {
            return Err(err_at("NF-LMP-002", "$.env_allowlist", format!("env_allowlist 最多 {MAX_ENV_ALLOWLIST} 项")));
        }
        let mut seen: BTreeSet<String> = BTreeSet::new();
        for (i, item) in arr.iter().enumerate() {
            let s = item.as_str().ok_or_else(|| err_at("NF-LMP-002", &format!("$.env_allowlist[{i}]"), "env_allowlist 每项必须是 string"))?;
            let b = s.as_bytes();
            let ok = !b.is_empty() && b.len() <= 64 && (b[0].is_ascii_alphabetic() || b[0] == b'_') && b.iter().all(|c| c.is_ascii_alphanumeric() || *c == b'_');
            if !ok {
                return Err(err_at("NF-LMP-002", &format!("$.env_allowlist[{i}]"), format!("环境变量名非法：{s:?}")));
            }
            if looks_secret_name(s) {
                return Err(err_at("NF-LMP-002", &format!("$.env_allowlist[{i}]"), format!("拒绝把疑似密钥/认证环境变量 {s} 传给本地 provider（不存密钥、不透传密钥）")));
            }
            if !seen.insert(s.to_string()) {
                return Err(err_at("NF-LMP-002", &format!("$.env_allowlist[{i}]"), format!("env_allowlist 重复：{s}")));
            }
            env_allowlist.push(s.to_string());
        }
    }
    env_allowlist.sort();
    let provider_card_id = match obj.get("provider_card_id") {
        None | Some(Value::Null) => None,
        Some(Value::String(s)) => Some(s.trim().to_string()),
        Some(_) => return Err(err_at("NF-LMP-002", "$.provider_card_id", "provider_card_id 必须是 string")),
    };
    let mut command_out: Option<String> = None;
    let mut args_out: Vec<String> = Vec::new();
    let mut endpoint_out: Option<String> = None;
    if mode == "command" {
        if obj.contains_key("endpoint") {
            return Err(err_at("NF-LMP-002", "$.endpoint", "mode=command 不允许 endpoint（命令式 provider 只走 stdio，不开 socket）"));
        }
        let command = obj.get("command").and_then(Value::as_str).map(str::trim).unwrap_or("").to_string();
        if command.is_empty() || command.chars().count() > 400 {
            return Err(err_at("NF-LMP-002", "$.command", "mode=command 必须给 command（本地可执行命令，1..=400 字符）"));
        }
        if has_url_scheme(&command) {
            return Err(err_at("NF-LMP-002", "$.command", "command 不得是 URL（拒绝远端 URL；只接受本地可执行命令）"));
        }
        if let Some(av) = obj.get("args") {
            let arr = av.as_array().ok_or_else(|| err_at("NF-LMP-002", "$.args", "args 必须是字符串数组"))?;
            if arr.len() > MAX_ARGS {
                return Err(err_at("NF-LMP-002", "$.args", format!("args 最多 {MAX_ARGS} 项")));
            }
            for (i, a) in arr.iter().enumerate() {
                let s = a.as_str().ok_or_else(|| err_at("NF-LMP-002", &format!("$.args[{i}]"), "args 每项必须是 string"))?;
                if s.chars().count() > MAX_ARG_LEN {
                    return Err(err_at("NF-LMP-002", &format!("$.args[{i}]"), format!("arg 过长（>{MAX_ARG_LEN} 字符）")));
                }
                if has_url_scheme(s) {
                    return Err(err_at("NF-LMP-002", &format!("$.args[{i}]"), "args 不得包含远端 URL（拒绝 http/https/ws/ftp 等外部地址；本地模型接入不联网外部）"));
                }
                args_out.push(s.to_string());
            }
        }
        command_out = Some(command);
    } else {
        if obj.contains_key("command") || obj.contains_key("args") {
            return Err(err_at("NF-LMP-002", "$.command", "mode=ollama_http 不允许 command/args（只走本地 endpoint）"));
        }
        let ep_raw = obj.get("endpoint").and_then(Value::as_str).map(str::trim).unwrap_or("");
        if ep_raw.is_empty() {
            return Err(err_at("NF-LMP-002", "$.endpoint", "mode=ollama_http 必须给本地 endpoint（http://localhost:<port> 或 http://127.0.0.1:<port>）"));
        }
        let ep = parse_local_endpoint(ep_raw).map_err(|m| err_at("NF-LMP-002", "$.endpoint", m))?;
        endpoint_out = Some(format!("http://{}", ep.host_header));
    }
    let card_digest = if let Some(cid) = &provider_card_id {
        let card = linked_card(root, cid).map_err(|e| err_at("NF-LMP-046", "$.provider_card_id", e.message).with_fix(e.fix))?;
        Some(sv(&card, "provider_digest").to_string())
    } else {
        None
    };
    let _ = card_digest;
    let mut m = Map::new();
    m.insert("schema".into(), json!("nf-local-provider/1"));
    m.insert("id".into(), json!(id));
    m.insert("name".into(), json!(name));
    m.insert("mode".into(), json!(mode));
    if let Some(c) = command_out { m.insert("command".into(), json!(c)); }
    if mode == "command" { m.insert("args".into(), json!(args_out)); }
    if let Some(ep) = endpoint_out { m.insert("endpoint".into(), json!(ep)); }
    m.insert("model".into(), json!(model));
    m.insert("timeout_ms".into(), json!(timeout_ms));
    m.insert("env_allowlist".into(), json!(env_allowlist));
    m.insert("network_policy".into(), json!("local_only"));
    if let Some(cid) = provider_card_id { m.insert("provider_card_id".into(), json!(cid)); }
    let calc = dg(&Value::Object(m.clone()));
    if let Some(declared) = obj.get("config_digest").and_then(Value::as_str) {
        if declared != calc {
            return Err(err_at("NF-LMP-002", "$.config_digest", format!("声明 config_digest {declared} 与复算 {calc} 不符（配置被改/摘要不对）")).with_fix("去掉 config_digest 由核心计算，或按核心返回的 config_digest 修正"));
        }
    }
    m.insert("config_digest".into(), json!(calc));
    Ok(Value::Object(m))
}

fn load_provider(root: &Path, id: &str) -> Result<Value, CoreError> {
    if !valid_id(id) {
        return Err(err_at("NF-LMP-002", "$.provider_id", format!("provider_id 非法：{id:?}（^[a-z][a-z0-9_-]{{1,63}}$）")));
    }
    let rel = format!("{PROVIDERS_DIR}/{id}.json");
    let p = root.join(PROVIDERS_DIR).join(format!("{id}.json"));
    if !p.is_file() {
        return Err(err_at("NF-LMP-004", "$.provider_id", format!("本地 provider {id} 不存在（{rel} 未找到）；先 nf local-model config 保存配置，或 nf local-model list 查看")).with_fix("先用 nf local-model config --root D --config file.json --confirm --reason ... 保存 nf-local-provider/1 配置"));
    }
    let bytes = fs::read(&p).map_err(|e| err_at("NF-LMP-011", "$.provider_id", format!("读取 {rel} 失败：{e}")))?;
    let raw: Value = serde_json::from_slice(&bytes).map_err(|e| err_at("NF-LMP-011", "$.provider_id", format!("已存 {rel} 不是合法 JSON（被改/损坏）：{e}")).with_fix("不要手改 local-providers/*.json；用 nf local-model config 重新保存合法配置"))?;
    if raw.get("id").and_then(Value::as_str) != Some(id) {
        return Err(err_at("NF-LMP-011", "$.provider_id", format!("{rel} 内的 id 与文件名不符（被改/改名）")).with_fix("恢复原文件名或重新保存配置"));
    }
    let declared = raw.get("config_digest").and_then(Value::as_str).unwrap_or("").to_string();
    let mut m = raw.as_object().cloned().unwrap_or_default();
    m.remove("config_digest");
    let calc = dg(&Value::Object(m));
    if declared != calc {
        return Err(err_at("NF-LMP-011", "$.config_digest", format!("已存 {rel} 的 config_digest 复算不符（声明 {declared}，复算 {calc}）：配置被改/损坏")).with_fix("不要手改 local-providers/*.json；用 nf local-model config 重新保存"));
    }
    let norm = normalize_config(&raw, root).map_err(|e| err_at("NF-LMP-011", e.path.as_deref().unwrap_or("$"), format!("已存配置复核不过：{}", e.message)).with_fix("不要手改 local-providers/*.json；用 nf local-model config 重新保存合法配置"))?;
    if sv(&norm, "config_digest") != declared {
        return Err(err_at("NF-LMP-011", "$.config_digest", "已存配置归一化摘要与声明不符（配置被改）"));
    }
    Ok(norm)
}

// ---------------------------------------------------------------- process execution

enum ExecError {
    Missing(String),
    NotExecutable(String),
    Timeout(u64),
    Io(String),
}

struct Captured {
    stdout: Vec<u8>,
    stderr: Vec<u8>,
    exit_code: i32,
}

fn resolve_program(command: &str) -> Result<PathBuf, ExecError> {
    let c = command.trim();
    if c.is_empty() {
        return Err(ExecError::Missing("空命令".to_string()));
    }
    if c.contains('/') || c.contains('\\') || Path::new(c).is_absolute() {
        let p = PathBuf::from(c);
        if p.is_file() {
            return Ok(p);
        }
        return Err(ExecError::Missing(format!("命令路径不存在或不是文件：{c}")));
    }
    let path_var = env::var_os("PATH").unwrap_or_default();
    #[cfg(windows)]
    let mut exts: Vec<String> = env::var("PATHEXT").unwrap_or_else(|_| ".COM;.EXE;.BAT;.CMD".to_string()).split(';').filter(|s| !s.is_empty()).map(|s| s.to_ascii_lowercase()).collect();
    #[cfg(not(windows))]
    let mut exts: Vec<String> = vec![String::new()];
    #[cfg(windows)]
    exts.push(String::new());
    for dir in env::split_paths(&path_var) {
        if dir.as_os_str().is_empty() {
            continue;
        }
        for ext in &exts {
            let cand = if ext.is_empty() { dir.join(c) } else { dir.join(format!("{c}{ext}")) };
            if cand.is_file() {
                #[cfg(windows)]
                {
                    let e = cand.extension().and_then(|s| s.to_str()).unwrap_or("").to_ascii_lowercase();
                    if e == "bat" || e == "cmd" {
                        continue;
                    }
                }
                return Ok(cand);
            }
        }
    }
    Err(ExecError::Missing(format!("在 PATH 中找不到命令 {c}")))
}

fn read_bounded<R: Read>(mut r: R, cap: usize) -> (Vec<u8>, bool) {
    let mut out: Vec<u8> = Vec::new();
    let mut buf = [0u8; 8192];
    let mut truncated = false;
    loop {
        match r.read(&mut buf) {
            Ok(0) => break,
            Ok(n) => {
                if out.len() < cap {
                    let room = cap - out.len();
                    let take = n.min(room);
                    out.extend_from_slice(&buf[..take]);
                    if take < n {
                        truncated = true;
                    }
                } else {
                    truncated = true;
                }
            }
            Err(_) => break,
        }
    }
    (out, truncated)
}

fn build_env(cfg: &Value) -> Vec<(String, String)> {
    let mut out: Vec<(String, String)> = Vec::new();
    if let Some(arr) = cfg.get("env_allowlist").and_then(Value::as_array) {
        for a in arr {
            if let Some(k) = a.as_str() {
                if let Ok(v) = env::var(k) {
                    out.push((k.to_string(), v));
                }
            }
        }
    }
    out
}

fn run_program(program: &Path, args: &[String], envs: &[(String, String)], input: &[u8], timeout_ms: u64, out_cap: usize, err_cap: usize) -> Result<Captured, ExecError> {
    let mut cmd = Command::new(program);
    cmd.args(args).stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::piped()).env_clear();
    #[cfg(windows)]
    {
        for k in ["SYSTEMROOT", "WINDIR", "TEMP", "TMP", "COMSPEC", "PATHEXT", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "OS"] {
            if let Ok(v) = env::var(k) {
                cmd.env(k, v);
            }
        }
    }
    #[cfg(not(windows))]
    {
        for k in ["PATH", "HOME", "LANG"] {
            if let Ok(v) = env::var(k) {
                cmd.env(k, v);
            }
        }
    }
    for (k, v) in envs {
        cmd.env(k, v);
    }
    let mut child = cmd.spawn().map_err(|e| {
        use std::io::ErrorKind::*;
        match e.kind() {
            NotFound => ExecError::Missing(format!("无法启动（找不到可执行文件）：{e}")),
            PermissionDenied => ExecError::NotExecutable(format!("无法启动（不可执行/权限不足）：{e}")),
            _ => ExecError::Io(format!("无法启动子进程：{e}")),
        }
    })?;
    let mut stdin = child.stdin.take().expect("piped stdin");
    let inp = input.to_vec();
    thread::spawn(move || {
        let _ = stdin.write_all(&inp);
        let _ = stdin.flush();
    });
    let out = child.stdout.take().expect("piped stdout");
    let errp = child.stderr.take().expect("piped stderr");
    let (tx_o, rx_o) = mpsc::channel();
    let (tx_e, rx_e) = mpsc::channel();
    thread::spawn(move || {
        let r = read_bounded(out, out_cap);
        let _ = tx_o.send(r);
    });
    thread::spawn(move || {
        let r = read_bounded(errp, err_cap);
        let _ = tx_e.send(r);
    });
    let start = Instant::now();
    let status;
    loop {
        match child.try_wait() {
            Ok(Some(s)) => {
                status = s;
                break;
            }
            Ok(None) => {
                if start.elapsed() >= Duration::from_millis(timeout_ms) {
                    let _ = child.kill();
                    let _ = child.wait();
                    return Err(ExecError::Timeout(timeout_ms));
                }
                thread::sleep(Duration::from_millis(5));
            }
            Err(e) => {
                let _ = child.kill();
                let _ = child.wait();
                return Err(ExecError::Io(format!("等待子进程失败：{e}")));
            }
        }
    }
    let wait = Duration::from_millis(1500);
    let (stdout, _to) = rx_o.recv_timeout(wait).unwrap_or((Vec::new(), false));
    let (stderr, _te) = rx_e.recv_timeout(wait).unwrap_or((Vec::new(), false));
    Ok(Captured { stdout, stderr, exit_code: status.code().unwrap_or(-1) })
}

fn exec_err(stage: &str, pid: &str, e: ExecError) -> CoreError {
    match e {
        ExecError::Missing(m) => err("NF-LMP-020", format!("本地命令不存在或不可执行（reason=command_not_found, stage={stage}, provider={pid}）：{m}"))
            .with_fix("安装本地可执行命令，或把 command 改为存在的可执行文件绝对路径（或改用 mode=ollama_http 连本地 Ollama）；不联网外部、不回退云服务")
            .at("$.provider_id"),
        ExecError::NotExecutable(m) => err("NF-LMP-020", format!("本地命令不可执行（reason=command_not_executable, stage={stage}, provider={pid}）：{m}"))
            .with_fix("检查本地命令的执行权限/路径；换成可执行文件；不联网外部")
            .at("$.provider_id"),
        ExecError::Timeout(ms) => err("NF-LMP-021", format!("本地命令超时（reason=timeout, stage={stage}, provider={pid}, timeout_ms={ms}）：已终止子进程"))
            .with_fix("检查本地命令为何卡住；必要时提高 timeout_ms（≤600000）；超时 fail-closed 零写、不入稿")
            .at("$.provider_id"),
        ExecError::Io(m) => err("NF-LMP-020", format!("本地命令启动/等待失败（reason=spawn_failed, stage={stage}, provider={pid}）：{m}"))
            .with_fix("检查 command/args 与本地环境；零写、不回退云服务")
            .at("$.provider_id"),
    }
}

// ---------------------------------------------------------------- localhost-only HTTP

enum HttpError {
    Timeout,
    Connect(String),
    Protocol(String),
}

fn http_err(stage: &str, pid: &str, cfg: &Value, e: HttpError, timeout_ms: u64) -> CoreError {
    let endpoint = sv(cfg, "endpoint");
    match e {
        HttpError::Timeout => err("NF-LMP-021", format!("本地 Ollama 请求超时（reason=timeout, stage={stage}, provider={pid}, endpoint={endpoint}, timeout_ms={timeout_ms}）"))
            .with_fix("确认本地 Ollama 服务正常并提高 timeout_ms；不访问外部 endpoint")
            .at("$.provider_id"),
        HttpError::Connect(m) => err("NF-LMP-024", format!("本地 Ollama 不可用（status=unavailable, reason=ollama_unavailable, stage={stage}, provider={pid}, endpoint={endpoint}）：{m}"))
            .with_fix(format!("请先启动本地 Ollama 服务（ollama serve，监听 127.0.0.1:11434）并拉取模型；或改用 mode=command 本地命令；当前未连接任何外部服务"))
            .at("$.provider_id"),
        HttpError::Protocol(m) => err("NF-LMP-024", format!("本地 Ollama 响应无效（status=unavailable, reason=invalid_response, stage={stage}, provider={pid}, endpoint={endpoint}）：{m}"))
            .with_fix("确认 endpoint 指向本地 Ollama 的根地址（http://127.0.0.1:11434）；或改用 mode=command")
            .at("$.provider_id"),
    }
}

fn connect_local(ep: &LocalEndpoint, timeout_ms: u64) -> Result<TcpStream, HttpError> {
    let addrs: Vec<SocketAddr> = (ep.host.as_str(), ep.port).to_socket_addrs().map_err(|e| HttpError::Connect(format!("解析本地主机失败：{e}")))?.collect();
    let deadline = Instant::now() + Duration::from_millis(timeout_ms);
    let mut last = String::from("无可用地址");
    for a in addrs {
        let rem = deadline.saturating_duration_since(Instant::now());
        if rem.is_zero() {
            return Err(HttpError::Timeout);
        }
        match TcpStream::connect_timeout(&a, rem) {
            Ok(s) => {
                let _ = s.set_read_timeout(Some(Duration::from_millis(timeout_ms)));
                let _ = s.set_write_timeout(Some(Duration::from_millis(timeout_ms)));
                return Ok(s);
            }
            Err(e) => {
                if e.kind() == std::io::ErrorKind::TimedOut || e.kind() == std::io::ErrorKind::WouldBlock {
                    return Err(HttpError::Timeout);
                }
                last = e.to_string();
            }
        }
    }
    Err(HttpError::Connect(last))
}

fn decode_chunked(data: &[u8]) -> Result<Vec<u8>, HttpError> {
    let mut out: Vec<u8> = Vec::new();
    let mut i = 0usize;
    loop {
        let rest = &data[i..];
        let pos = rest.windows(2).position(|w| w == b"\r\n").ok_or_else(|| HttpError::Protocol("chunked 响应缺 CRLF".to_string()))?;
        let line = String::from_utf8_lossy(&rest[..pos]);
        let szs = line.split(';').next().unwrap_or("").trim();
        let size = usize::from_str_radix(szs, 16).map_err(|_| HttpError::Protocol(format!("chunked 大小非法：{szs:?}")))?;
        i += pos + 2;
        if size == 0 {
            break;
        }
        if i + size > data.len() {
            return Err(HttpError::Protocol("chunked 响应截断".to_string()));
        }
        out.extend_from_slice(&data[i..i + size]);
        i += size + 2;
        if i > data.len() {
            return Err(HttpError::Protocol("chunked 响应结尾截断".to_string()));
        }
    }
    Ok(out)
}

fn http_request(ep: &LocalEndpoint, method: &str, path: &str, body: Option<&[u8]>, timeout_ms: u64) -> Result<(u16, String), HttpError> {
    let mut stream = connect_local(ep, timeout_ms)?;
    let mut req = format!("{method} {path} HTTP/1.1\r\nHost: {}\r\nAccept: application/json\r\nConnection: close\r\n", ep.host_header);
    if let Some(b) = body {
        req.push_str("Content-Type: application/json\r\n");
        req.push_str(&format!("Content-Length: {}\r\n", b.len()));
    }
    req.push_str("\r\n");
    let mut buf = req.into_bytes();
    if let Some(b) = body {
        buf.extend_from_slice(b);
    }
    stream.write_all(&buf).map_err(|e| {
        let k = e.kind();
        if k == std::io::ErrorKind::TimedOut || k == std::io::ErrorKind::WouldBlock { HttpError::Timeout } else { HttpError::Connect(format!("写请求失败：{e}")) }
    })?;
    let _ = stream.flush();
    let mut raw: Vec<u8> = Vec::new();
    let mut tmp = [0u8; 8192];
    loop {
        match stream.read(&mut tmp) {
            Ok(0) => break,
            Ok(n) => {
                raw.extend_from_slice(&tmp[..n]);
                if raw.len() > 16 * 1024 * 1024 {
                    return Err(HttpError::Protocol("响应超过 16MiB 上限".to_string()));
                }
            }
            Err(e) => {
                let k = e.kind();
                if k == std::io::ErrorKind::TimedOut || k == std::io::ErrorKind::WouldBlock { return Err(HttpError::Timeout); }
                return Err(HttpError::Connect(format!("读响应失败：{e}")));
            }
        }
    }
    let pos = raw.windows(4).position(|w| w == b"\r\n\r\n").ok_or_else(|| HttpError::Protocol("HTTP 响应缺少头结束标记".to_string()))?;
    let head = String::from_utf8_lossy(&raw[..pos]);
    let mut lines = head.lines();
    let status_line = lines.next().ok_or_else(|| HttpError::Protocol("HTTP 响应为空".to_string()))?;
    let status: u16 = status_line.split_whitespace().nth(1).and_then(|s| s.parse::<u16>().ok()).ok_or_else(|| HttpError::Protocol(format!("HTTP 状态行非法：{status_line:?}")))?;
    let mut chunked = false;
    let mut clen: Option<usize> = None;
    for line in lines {
        let l = line.to_ascii_lowercase();
        if let Some(v) = l.strip_prefix("transfer-encoding:") {
            if v.contains("chunked") {
                chunked = true;
            }
        }
        if let Some(v) = l.strip_prefix("content-length:") {
            clen = v.trim().parse::<usize>().ok();
        }
    }
    let b = &raw[pos + 4..];
    let decoded: Vec<u8> = if chunked {
        decode_chunked(b)?
    } else if let Some(n) = clen {
        b[..n.min(b.len())].to_vec()
    } else {
        b.to_vec()
    };
    Ok((status, String::from_utf8_lossy(&decoded).to_string()))
}

// ---------------------------------------------------------------- ops: provider config

pub fn local_provider_save_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err("NF-LMP-001", "local-provider-save 请求必须是 JSON object"));
    }
    let root = req_root(req)?;
    let _gate = check_write_gate(req, "local-provider-save")?;
    let raw = req.get("config").ok_or_else(|| err_at("NF-LMP-001", "$.config", "缺必填字段 config（nf-local-provider/1 草稿）"))?;
    let norm = normalize_config(raw, &root)?;
    let id = sv(&norm, "id").to_string();
    let path = root.join(PROVIDERS_DIR).join(format!("{id}.json"));
    atomic_write_json(&path, &norm, "NF-LMP-010")?;
    self_check(PROVIDER_SCHEMA_NAME, &norm)?;
    Ok((0, norm))
}

pub fn local_provider_show_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err("NF-LMP-001", "local-provider-show 请求必须是 JSON object"));
    }
    let root = req_root(req)?;
    let pid = req.get("provider_id").and_then(Value::as_str).or_else(|| req.get("id").and_then(Value::as_str)).map(str::trim).filter(|s| !s.is_empty())
        .ok_or_else(|| err_at("NF-LMP-001", "$.provider_id", "缺必填字段 provider_id"))?;
    let cfg = load_provider(&root, pid)?;
    self_check(PROVIDER_SCHEMA_NAME, &cfg)?;
    Ok((0, cfg))
}

pub fn local_provider_list_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err("NF-LMP-001", "local-provider-list 请求必须是 JSON object"));
    }
    let root = req_root(req)?;
    let dir = root.join(PROVIDERS_DIR);
    let mut names: Vec<String> = Vec::new();
    if let Ok(rd) = fs::read_dir(&dir) {
        for e in rd.flatten() {
            let name = e.file_name().to_string_lossy().into_owned();
            if name.starts_with('.') || !name.ends_with(".json") {
                continue;
            }
            names.push(name);
        }
    }
    names.sort();
    let mut providers: Vec<Value> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    for name in &names {
        let stem = name.trim_end_matches(".json").to_string();
        let rel = format!("{PROVIDERS_DIR}/{name}");
        match load_provider(&root, &stem) {
            Ok(cfg) => {
                if let Err(e) = self_check(PROVIDER_SCHEMA_NAME, &cfg) {
                    invalid.push(json!({"provider_id": stem, "path": rel, "code": e.code, "message": e.message, "fix": e.fix}));
                } else {
                    providers.push(cfg);
                }
            }
            Err(e) => invalid.push(json!({"provider_id": stem, "path": rel, "code": e.code, "message": e.message, "fix": e.fix})),
        }
    }
    let list_digest = dg(&json!({"providers": providers, "invalid": invalid}));
    let out = json!({"schema": "nf-local-provider-list/1", "count": providers.len(), "providers": providers, "invalid": invalid, "list_digest": list_digest});
    self_check(PROVIDER_LIST_SCHEMA_NAME, &out)?;
    Ok((0, out))
}

// ---------------------------------------------------------------- ops: check

pub fn local_model_check_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err("NF-LMP-001", "local-model-check 请求必须是 JSON object"));
    }
    let root = req_root(req)?;
    let pid = req.get("provider_id").and_then(Value::as_str).or_else(|| req.get("id").and_then(Value::as_str)).map(str::trim).filter(|s| !s.is_empty())
        .ok_or_else(|| err_at("NF-LMP-001", "$.provider_id", "缺必填字段 provider_id"))?;
    let cfg = load_provider(&root, pid)?;
    let mode = sv(&cfg, "mode").to_string();
    let timeout = cfg.get("timeout_ms").and_then(Value::as_u64).unwrap_or(DEFAULT_TIMEOUT_MS);
    let start = Instant::now();
    let mut version: Option<String> = None;
    let mut detail: Option<String> = None;
    let card_digest: Option<String> = match cfg.get("provider_card_id").and_then(Value::as_str) {
        Some(cid) => Some(sv(&linked_card(&root, cid)?, "provider_digest").to_string()),
        None => None,
    };
    match mode.as_str() {
        "command" => {
            let command = sv(&cfg, "command").to_string();
            let mut args: Vec<String> = cfg.get("args").and_then(Value::as_array).map(|a| a.iter().filter_map(|x| x.as_str().map(str::to_string)).collect()).unwrap_or_default();
            args.push("--version".to_string());
            let program = resolve_program(&command).map_err(|e| exec_err("check", pid, e))?;
            let envs = build_env(&cfg);
            let cap = run_program(&program, &args, &envs, &[], timeout, 65536, MAX_STDERR_BYTES).map_err(|e| exec_err("check", pid, e))?;
            if cap.exit_code != 0 {
                return Err(err("NF-LMP-022", format!("本地命令检查非零退出（reason=nonzero, stage=check, provider={pid}, exit={}）：stderr: {}", cap.exit_code, snippet(&cap.stderr)))
                    .with_fix("确认 command/args 正确且命令支持 --version 并正常退出（exit 0）；修本地配置或换本地 provider；零写、不回退云服务")
                    .at("$.provider_id"));
            }
            let text = if !cap.stdout.is_empty() { String::from_utf8_lossy(&cap.stdout).to_string() } else { String::from_utf8_lossy(&cap.stderr).to_string() };
            let lines: Vec<&str> = text.lines().map(str::trim).filter(|l| !l.is_empty()).collect();
            if lines.is_empty() {
                return Err(err("NF-LMP-023", format!("本地命令检查无输出（reason=empty_response, stage=check, provider={pid}）"))
                    .with_fix("本地命令 --version 应输出版本信息（stdout 或 stderr）；修 command/args 或换本地 provider")
                    .at("$.provider_id"));
            }
            // 版本行：优先非 Warning 行；只有警告时取含 version 的行并去掉 Warning: 前缀（如 ollama --version 的 "client version is 0.40.17"）。
            let chosen = lines.iter().find(|l| !l.to_ascii_lowercase().starts_with("warning:")).copied()
                .or_else(|| lines.iter().find(|l| l.to_ascii_lowercase().contains("version")).copied())
                .unwrap_or(lines[0]);
            let cleaned = chosen.strip_prefix("Warning:").or_else(|| chosen.strip_prefix("warning:")).unwrap_or(chosen).trim();
            let ver = if cleaned.is_empty() { chosen } else { cleaned };
            version = Some(truncate_chars(ver, 200));
            detail = Some(format!("command --version exit=0; stderr_chars={}", cap.stderr.len()));
        }
        "ollama_http" => {
            let ep = parse_local_endpoint(sv(&cfg, "endpoint")).map_err(|m| err_at("NF-LMP-002", "$.endpoint", m))?;
            let (status, body) = http_request(&ep, "GET", "/api/tags", None, timeout).map_err(|e| http_err("check", pid, &cfg, e, timeout))?;
            if status != 200 {
                return Err(err("NF-LMP-024", format!("本地 Ollama 不可用（status=unavailable, reason=ollama_unavailable, stage=check, provider={pid}, http_status={status}）：{}", snippet(body.as_bytes())))
                    .with_fix("请先启动本地 Ollama 服务（ollama serve）并确认 endpoint 与端口；或改用 mode=command；不访问外部服务")
                    .at("$.provider_id"));
            }
            let tags: Value = serde_json::from_str(&body).map_err(|e| err("NF-LMP-024", format!("本地 Ollama /api/tags 响应不是合法 JSON（status=unavailable, reason=bad_response, provider={pid}）：{e}")).with_fix("确认 endpoint 指向真实本地 Ollama 服务；或改用 mode=command"))?;
            let model = sv(&cfg, "model");
            let names: Vec<String> = tags.get("models").and_then(Value::as_array).map(|a| a.iter().filter_map(|m| m.get("name").and_then(Value::as_str).map(str::to_string)).collect()).unwrap_or_default();
            let mut found = names.iter().any(|n| n == model);
            if !found && !model.contains(':') {
                found = names.iter().any(|n| n == &format!("{model}:latest"));
            }
            if !found {
                return Err(err("NF-LMP-025", format!("本地 Ollama 服务可达但模型未拉取（status=unavailable, reason=model_not_pulled, provider={pid}, model={model}, available_models={}）", names.len()))
                    .with_fix(format!("执行 ollama pull {model} 拉取模型，或把 model 改成 /api/tags 里已有的本地模型名；不访问外部服务"))
                    .at("$.model"));
            }
            detail = Some(format!("ollama /api/tags http=200; models={}; model_available=true", names.len()));
        }
        _ => return Err(err_at("NF-LMP-002", "$.mode", format!("未知 mode {mode}"))),
    }
    let latency_ms = start.elapsed().as_millis() as u64;
    let checked_at = opt_str(req, "at")?.map(|s| s.trim().to_string()).filter(|s| !s.is_empty()).unwrap_or_else(now_iso);
    let mut m = Map::new();
    m.insert("schema".into(), json!("nf-local-check/1"));
    m.insert("ok".into(), json!(true));
    m.insert("status".into(), json!("available"));
    m.insert("provider_id".into(), json!(sv(&cfg, "id")));
    m.insert("mode".into(), json!(mode));
    m.insert("model".into(), json!(sv(&cfg, "model")));
    m.insert("transport".into(), json!(if mode == "command" { "command_stdio" } else { "ollama_http_localhost" }));
    if let Some(v) = version { m.insert("version".into(), json!(v)); }
    if let Some(d) = detail { m.insert("detail".into(), json!(d)); }
    m.insert("latency_ms".into(), json!(latency_ms));
    m.insert("checked_at".into(), json!(checked_at));
    m.insert("config_digest".into(), json!(sv(&cfg, "config_digest")));
    if let Some(cid) = cfg.get("provider_card_id") { m.insert("provider_card_id".into(), cid.clone()); }
    if let Some(cd) = card_digest { m.insert("provider_card_digest".into(), json!(cd)); }
    let d = dg(&Value::Object(m.clone()));
    m.insert("check_digest".into(), json!(d));
    let out = Value::Object(m);
    self_check(CHECK_SCHEMA_NAME, &out)?;
    Ok((0, out))
}

// ---------------------------------------------------------------- ops: run

fn output_rejected(issue: &Value, fallback: &str) -> CoreError {
    let code = sv(issue, "code");
    let path = sv(issue, "path");
    let msg = sv(issue, "message");
    let fix = sv(issue, "fix");
    let detail = if msg.is_empty() { fallback.to_string() } else { format!("[{code}] {msg} @ {path}") };
    err("NF-LMP-042", format!("本地模型输出校验不过（reason=output_rejected, status=rejected）：{detail}；零写、未写 acceptance、不入稿"))
        .with_fix(if fix.is_empty() { "按槽位任务 output_schema/constraints/acceptance/constraint_packs 修正输出后重新运行；可先 nf slot-task submit 查看全部 issues".to_string() } else { format!("{fix}；零写、不入稿") })
        .at(if path.is_empty() { "$.output".to_string() } else { format!("$.output{}", &path[1..]) })
}

pub fn local_model_run_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err("NF-LMP-001", "local-model-run 请求必须是 JSON object"));
    }
    let root = req_root(req)?;
    let root_str = root.to_string_lossy().replace('\\', "/");
    let (by, at) = check_write_gate(req, "local-model-run")?;
    let pid = req.get("provider_id").and_then(Value::as_str).or_else(|| req.get("provider").and_then(Value::as_str)).map(str::trim).filter(|s| !s.is_empty())
        .ok_or_else(|| err_at("NF-LMP-001", "$.provider_id", "缺必填字段 provider_id（已存本地 provider id）"))?
        .to_string();
    let task_id = req.get("task_id").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty())
        .ok_or_else(|| err_at("NF-LMP-001", "$.task_id", "缺必填字段 task_id（V6-45 已存槽位任务 st_<16hex>）"))?
        .to_string();
    let call_id = req.get("call_id").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty())
        .ok_or_else(|| err_at("NF-LMP-001", "$.call_id", "缺必填字段 call_id（V6-48 已存 context manifest 的 call_id）"))?
        .to_string();
    let cfg = load_provider(&root, &pid)?;
    let mode = sv(&cfg, "mode").to_string();
    let model = sv(&cfg, "model").to_string();
    let timeout = cfg.get("timeout_ms").and_then(Value::as_u64).unwrap_or(DEFAULT_TIMEOUT_MS);
    let start = Instant::now();
    // 1) V6-45 task（复核）
    let task_show = crate::slot_task::slot_task_show_op(&json!({"root": root_str, "task_id": task_id}))
        .map_err(|e| err("NF-LMP-034", format!("读取 V6-45 槽位任务失败（reason=task_unavailable, {}）：{}", e.code, e.message)).with_fix(e.fix))?;
    let task = task_show.1.get("task").cloned().unwrap_or(Value::Null);
    let task_digest = task_show.1.get("task_digest").and_then(Value::as_str).unwrap_or("").to_string();
    if task_digest.is_empty() || sv(&task, "id") != task_id || sv(&task, "task_digest") != task_digest {
        return Err(err_at("NF-LMP-034", "$.task_id", format!("V6-45 任务 {task_id} 复核结果不一致（task_digest 缺失或 id 不符）；拒绝运行")).with_fix("用 nf slot-task show --root D --id st_… 复核任务；被改的任务不要运行"));
    }
    // 2) V6-48 context manifest（复核 context_digest）
    let ctx_show = crate::context_manifest::context_show_op(&json!({"root": root_str, "call_id": call_id}))
        .map_err(|e| err("NF-LMP-034", format!("读取 V6-48 上下文清单失败（reason=context_unavailable, {}）：{}", e.code, e.message)).with_fix(e.fix))?;
    let manifest = ctx_show.1;
    if sv(&manifest, "task_id") != task_id || sv(&manifest, "task_digest") != task_digest {
        return Err(err_at("NF-LMP-034", "$.call_id", format!("上下文清单 {call_id} 属于另一份任务（manifest task_id={}, task_digest={}；当前 task_id={task_id}, task_digest={task_digest}）：拒绝混用", sv(&manifest, "task_id"), sv(&manifest, "task_digest"))).with_fix("对当前 task 重新 nf context assemble 生成新 call_id，再用该 call_id 运行"));
    }
    let context_text = sv(&manifest, "context_text").to_string();
    let context_digest = sv(&manifest, "context_digest").to_string();
    if context_digest.len() != 64 {
        return Err(err_at("NF-LMP-034", "$.call_id", "上下文清单缺合法 context_digest；拒绝运行"));
    }
    // 2b) V6-54 minimal wiring: request reading_set_id or task attachment -> gate must allow
    let explicit_rs_id = req.get("reading_set_id").and_then(Value::as_str).map(str::trim).filter(|s| !s.is_empty()).map(str::to_string);
    let attached_rs = crate::reading_set::reading_set_attachment_get(&root, &task_id).map_err(|e| {
        err("NF-LMP-047", format!("V6-54 读集挂接记录无效（reason=reading_set_attachment_invalid）：{}；零写、未调用 provider", e.message)).with_fix(e.fix).at("$.reading_set_id")
    })?;
    let mut reading_set_fields: Option<(String, String)> = None;
    if explicit_rs_id.is_some() || attached_rs.is_some() {
        let gate_req = if let Some(rid) = &explicit_rs_id {
            json!({"root": root_str, "reading_set_id": rid})
        } else {
            json!({"root": root_str, "task_id": task_id})
        };
        let gate_res = crate::reading_set::reading_set_gate_op(&gate_req)
            .map_err(|e| err("NF-LMP-047", format!("V6-54 读集 gate 执行失败（{}）：{}；零写、未调用 provider", e.code, e.message)).with_fix(e.fix).at("$.reading_set_id"))?;
        let report = gate_res.1;
        let allowed = report.get("allowed").and_then(Value::as_bool).unwrap_or(false);
        let belongs = sv(&report, "task_id") == task_id && sv(&report, "task_digest") == task_digest;
        if !allowed || !belongs {
            let first = report.get("missing").and_then(Value::as_array).and_then(|a| a.first()).cloned().unwrap_or(Value::Null);
            let detail = if allowed { format!("读集属于另一任务（gate task_id={}, task_digest={}；当前 task_id={task_id}, task_digest={task_digest}）", sv(&report, "task_id"), sv(&report, "task_digest")) } else { format!("gate={}，{}", sv(&report, "reason"), sv(&first, "message")) };
            let fix = if allowed { "对当前任务重新 reading-set build/save/attach 后再运行".to_string() } else if !sv(&first, "fix").is_empty() { sv(&first, "fix").to_string() } else { "先 nf reading-set gate … 看 missing/fix：补回缺失文件、重新 build+save+attach 读集后再运行".to_string() };
            return Err(err_at("NF-LMP-047", "$.reading_set_id", format!("V6-54 读集未通过 gate（allowed=false，reason={}）：{detail}；零写、未调用本地 provider", sv(&report, "reason"))).with_fix(format!("{fix}；门禁不允许缺/坏/stale 读集仍放行")));
        }
        reading_set_fields = Some((sv(&report, "reading_set_id").to_string(), sv(&report, "reading_set_digest").to_string()));
    }
    // 3) provider request（精确 context_text / context_digest）
    let provider_request = json!({
        "schema": "nf-local-provider-request/1",
        "provider_id": pid,
        "model": model,
        "task": task,
        "context": {"call_id": call_id, "context_digest": context_digest, "context_text": context_text}
    });
    let mut provider_usage: Value = json!({});
    let output: Value;
    match mode.as_str() {
        "command" => {
            let command = sv(&cfg, "command").to_string();
            let args: Vec<String> = cfg.get("args").and_then(Value::as_array).map(|a| a.iter().filter_map(|x| x.as_str().map(str::to_string)).collect()).unwrap_or_default();
            let program = resolve_program(&command).map_err(|e| exec_err("run", &pid, e))?;
            let envs = build_env(&cfg);
            let stdin = canonical_string_allow_float(&provider_request);
            let cap = run_program(&program, &args, &envs, stdin.as_bytes(), timeout, MAX_STDOUT_BYTES, MAX_STDERR_BYTES).map_err(|e| exec_err("run", &pid, e))?;
            if cap.exit_code != 0 {
                return Err(err("NF-LMP-022", format!("本地 provider 运行非零退出（reason=nonzero, stage=run, provider={pid}, exit={}）：stderr: {}", cap.exit_code, snippet(&cap.stderr)))
                    .with_fix("检查本地 provider 的报错并修复（stdout 只放 JSON，日志写 stderr）；零写、不入稿、不回退云服务")
                    .at("$.provider_id"));
            }
            let text = String::from_utf8_lossy(&cap.stdout).to_string();
            let resp: Value = serde_json::from_str(&text).map_err(|e| err("NF-LMP-023", format!("本地 provider stdout 不是合法 JSON（reason=bad_json, stage=run, provider={pid}）：{e}；stderr: {}", snippet(&cap.stderr)))
                .with_fix("本地 provider 必须在 stdout 输出单个 JSON 对象 {\"output\": <槽位输出对象>, \"usage\"?: {...}}；日志写 stderr；零写、不入稿").at("$.output"))?;
            let obj = resp.as_object().ok_or_else(|| err("NF-LMP-023", format!("本地 provider stdout 顶层必须是 JSON 对象 {{\"output\": ...}}（reason=bad_response, provider={pid}）")).with_fix("stdout 输出 {\"output\": {...}}；日志写 stderr；零写、不入稿"))?;
            for k in obj.keys() {
                if k != "output" && k != "usage" {
                    return Err(err("NF-LMP-023", format!("本地 provider stdout 顶层含未知字段 {k}（reason=bad_response, provider={pid}）")).with_fix("stdout 只允许 output 与可选 usage；零写、不入稿"));
                }
            }
            let out = obj.get("output").cloned().ok_or_else(|| err("NF-LMP-023", format!("本地 provider stdout 缺 output 字段（reason=bad_response, provider={pid}）")).with_fix("stdout 输出 {\"output\": {...}}；零写、不入稿"))?;
            if let Some(u) = obj.get("usage") {
                if !u.is_object() {
                    return Err(err("NF-LMP-023", format!("本地 provider usage 必须是对象（reason=bad_response, provider={pid}）")).with_fix("usage 可省略或给对象（如 {input_tokens,output_tokens}）"));
                }
                provider_usage = u.clone();
            }
            output = out;
        }
        "ollama_http" => {
            let ep = parse_local_endpoint(sv(&cfg, "endpoint")).map_err(|m| err_at("NF-LMP-002", "$.endpoint", m))?;
            let body = json!({
                "model": model,
                "stream": false,
                "format": "json",
                "options": {"temperature": 0},
                "messages": [
                    {"role": "system", "content": "你是本地模型。只输出一个满足槽位任务 output_schema 的 JSON 对象；不要 Markdown，不要解释。"},
                    {"role": "user", "content": canonical_string_allow_float(&provider_request)}
                ]
            });
            let body_s = canonical_string_allow_float(&body);
            let (status, resp_body) = http_request(&ep, "POST", "/api/chat", Some(body_s.as_bytes()), timeout).map_err(|e| http_err("run", &pid, &cfg, e, timeout))?;
            if status != 200 {
                let code = if status == 404 { "NF-LMP-025" } else { "NF-LMP-024" };
                return Err(err(code, format!("本地 Ollama 运行失败（reason=ollama_http_error, stage=run, provider={pid}, http_status={status}）：{}", snippet(resp_body.as_bytes())))
                    .with_fix("确认本地 Ollama 运行中且模型已拉取（ollama list）；或改用 mode=command")
                    .at("$.provider_id"));
            }
            let rv: Value = serde_json::from_str(&resp_body).map_err(|e| err("NF-LMP-024", format!("本地 Ollama 响应不是合法 JSON（reason=bad_response, provider={pid}）：{e}")).with_fix("确认本地 Ollama 版本/接口；或改用 mode=command"))?;
            let content = rv.get("message").and_then(|m| m.get("content")).and_then(Value::as_str)
                .ok_or_else(|| err("NF-LMP-024", format!("本地 Ollama 响应缺 message.content（reason=bad_response, provider={pid}）")).with_fix("确认本地 Ollama /api/chat 响应正常；或改用 mode=command"))?;
            output = serde_json::from_str::<Value>(content).map_err(|e| err("NF-LMP-023", format!("本地 Ollama 模型输出不是合法 JSON（reason=bad_json, stage=run, provider={pid}）：{e}；content 前缀：{}", truncate_chars(content, 160)))
                .with_fix("本地模型需按 output_schema 输出纯 JSON；可给模型更多约束/换模型；零写、不入稿").at("$.output"))?;
            let mut u = Map::new();
            if let Some(n) = rv.get("prompt_eval_count").and_then(Value::as_u64) { u.insert("input_tokens".into(), json!(n)); }
            if let Some(n) = rv.get("eval_count").and_then(Value::as_u64) { u.insert("output_tokens".into(), json!(n)); }
            if u.contains_key("input_tokens") || u.contains_key("output_tokens") {
                let tot = rv.get("prompt_eval_count").and_then(Value::as_u64).unwrap_or(0) + rv.get("eval_count").and_then(Value::as_u64).unwrap_or(0);
                u.insert("total_tokens".into(), json!(tot));
            }
            provider_usage = Value::Object(u);
        }
        _ => return Err(err_at("NF-LMP-002", "$.mode", format!("未知 mode {mode}"))),
    }
    // 4) validate output against V6-45 task（output_schema/constraints/acceptance）—只读
    let sub_res = crate::slot_task::slot_task_submit_op(&json!({"root": root_str, "task_id": task_id, "output": output, "model": {"provider": pid, "name": model}}))
        .map_err(|e| err("NF-LMP-042", format!("输出校验执行失败（reason=validation_error, {}）：{}", e.code, e.message)).with_fix(e.fix))?;
    let sub = sub_res.1;
    if sv(&sub, "status") != "accepted" {
        let first = sub.get("issues").and_then(Value::as_array).and_then(|a| a.first()).cloned().unwrap_or_else(|| json!({"code": "NF-LMP-042", "path": "$", "message": "输出未通过槽位任务校验", "fix": "按 output_schema/constraints/acceptance 修正输出后重跑"}));
        return Err(output_rejected(&first, "输出未通过槽位任务 output_schema/constraints/acceptance"));
    }
    // 5) V6-49 constraint packs（挂接到 task 的 pinned 包）
    let (cissues, cchecks) = crate::constraint_pack::evaluate_attached(&root, &task, &output);
    if let Some(first) = cissues.first() {
        return Err(output_rejected(first, "输出违反挂接的约束包"));
    }
    let mut checks: Vec<Value> = sub.get("checks").and_then(Value::as_array).cloned().unwrap_or_default();
    checks.extend(cchecks);
    // 6) build run record（只有全部通过才走到这里）
    let output_digest = dg(&output);
    let output_chars = canonical_string_allow_float(&output).chars().count();
    let mut usage = Map::new();
    usage.insert("context_chars".into(), json!(context_text.chars().count()));
    usage.insert("output_chars".into(), json!(output_chars));
    if let Some(pu) = provider_usage.as_object() {
        for (k, v) in pu {
            usage.entry(k.clone()).or_insert_with(|| v.clone());
        }
    }
    let card = match cfg.get("provider_card_id").and_then(Value::as_str) {
        Some(cid) => Some(linked_card(&root, cid)?),
        None => None,
    };
    let mut core = Map::new();
    core.insert("schema".into(), json!("nf-local-run/1"));
    core.insert("provider_id".into(), json!(pid));
    core.insert("mode".into(), json!(mode));
    core.insert("model".into(), json!(model));
    core.insert("config_digest".into(), json!(sv(&cfg, "config_digest")));
    if let Some(c) = &card {
        core.insert("provider_card_id".into(), json!(sv(c, "id")));
        core.insert("provider_card_digest".into(), json!(sv(c, "provider_digest")));
    }
    core.insert("task_id".into(), json!(task_id));
    core.insert("task_digest".into(), json!(task_digest));
    core.insert("context_call_id".into(), json!(call_id));
    core.insert("context_digest".into(), json!(context_digest));
    core.insert("context_chars".into(), json!(context_text.chars().count()));
    if let Some((rid, rdg)) = &reading_set_fields { core.insert("reading_set_id".into(), json!(rid)); core.insert("reading_set_digest".into(), json!(rdg)); }
    core.insert("output".into(), output.clone());
    core.insert("output_digest".into(), json!(output_digest));
    core.insert("validation".into(), json!({"valid": true, "issues": [], "checks": checks}));
    core.insert("status".into(), json!("accepted"));
    core.insert("usage".into(), Value::Object(usage));
    core.insert("network".into(), json!({
        "policy": "local_only",
        "transport": if mode == "command" { "command_stdio" } else { "ollama_http_localhost" },
        "core_outbound": "none",
        "external_network_used": false
    }));
    core.insert("at".into(), json!(at));
    core.insert("by".into(), json!(by));
    core.insert("reason".into(), json!(req.get("reason").and_then(Value::as_str).unwrap_or("").trim()));
    let run_digest = dg(&Value::Object(core.clone()));
    let run_id = format!("lr_{}", &run_digest[..16]);
    core.insert("run_id".into(), json!(run_id));
    core.insert("run_digest".into(), json!(run_digest));
    core.insert("duration_ms".into(), json!(start.elapsed().as_millis() as u64));
    let record = Value::Object(core);
    self_check(RUN_SCHEMA_NAME, &record)?;
    let path = root.join(RUNS_DIR).join(format!("{run_id}.json"));
    if path.is_file() {
        let existing = fs::read(&path).ok().and_then(|b| serde_json::from_slice::<Value>(&b).ok());
        match existing {
            Some(ex) if sv(&ex, "run_digest") == run_digest && sv(&ex, "run_id") == run_id => return Ok((0, ex)),
            _ => return Err(err("NF-LMP-043", format!("已存在 {RUNS_DIR}/{run_id}.json 但内容/摘要不同或被改；拒绝覆盖")).with_fix("检查 local-runs 下同 run_id 文件；不要手改运行记录；换 at/reason 重跑可生成新 run")),
        }
    }
    atomic_write_json(&path, &record, "NF-LMP-043")?;
    Ok((0, record))
}

// ---------------------------------------------------------------- run records: verify/show/list

fn issue_json(code: &str, path: &str, message: impl Into<String>, fix: impl Into<String>) -> Value {
    json!({"code": code, "path": path, "message": message.into(), "fix": fix.into()})
}

fn verify_run_value(rec: &Value, source: &str, filename_id: Option<&str>) -> Value {
    let mut issues: Vec<Value> = Vec::new();
    let ivs = crate::schema::validate(RUN_SCHEMA_NAME, rec);
    for i in &ivs {
        issues.push(issue_json("NF-LMP-044", if i.path.is_empty() { "$" } else { &i.path }, format!("nf-local-run/1 不合法：{}", i.message), "不要手改 local-runs/*.json；重新 nf local-model run 生成运行记录"));
    }
    let mut recomputed = String::new();
    let mut run_id = sv(rec, "run_id").to_string();
    if let Some(fid) = filename_id {
        if run_id.is_empty() {
            run_id = fid.to_string();
        }
    }
    if issues.is_empty() {
        let mut m = rec.as_object().cloned().unwrap_or_default();
        m.remove("run_id");
        m.remove("run_digest");
        m.remove("duration_ms");
        recomputed = dg(&Value::Object(m));
        if sv(rec, "run_digest") != recomputed {
            issues.push(issue_json("NF-LMP-044", "$.run_digest", format!("run_digest 复算不符（声明 {}，复算 {recomputed}）：运行记录被改/损坏", sv(rec, "run_digest")), "不要手改 local-runs/*.json；重新 nf local-model run 生成新记录"));
        }
        let want_id = format!("lr_{}", &recomputed[..16.min(recomputed.len())]);
        if sv(rec, "run_id") != want_id {
            issues.push(issue_json("NF-LMP-044", "$.run_id", format!("run_id 与 run_digest 不符（声明 {}，期望 {want_id}）", sv(rec, "run_id")), "不要手改运行记录；重新 nf local-model run"));
        }
        if let Some(fid) = filename_id {
            if sv(rec, "run_id") != fid {
                issues.push(issue_json("NF-LMP-044", "$.run_id", format!("文件名 {fid}.json 与 run_id {} 不符（被改名/移动）", sv(rec, "run_id")), "恢复原文件名 <run_id>.json；不要手改 local-runs"));
            }
        }
        let out_digest = dg(rec.get("output").unwrap_or(&Value::Null));
        if sv(rec, "output_digest") != out_digest {
            issues.push(issue_json("NF-LMP-044", "$.output_digest", format!("output_digest 复算不符（声明 {}，复算 {out_digest}）：output 被改", sv(rec, "output_digest")), "不要手改运行记录；重新 nf local-model run"));
        }
        if sv(rec, "status") != "accepted" || rec.get("validation").and_then(|v| v.get("valid")).and_then(Value::as_bool) != Some(true) || rec.get("validation").and_then(|v| v.get("issues")).and_then(Value::as_array).map(|a| !a.is_empty()).unwrap_or(true) {
            issues.push(issue_json("NF-LMP-044", "$.validation", "运行记录 status 必须为 accepted 且 validation.valid=true、issues=[]（未通过的输出不能被当作运行成功记录）", "不要手改运行记录；重新 nf local-model run"));
        }
    }
    let ok = issues.is_empty();
    let mut m = Map::new();
    m.insert("schema".into(), json!("nf-local-run-verify/1"));
    m.insert("ok".into(), json!(ok));
    m.insert("run_id".into(), json!(run_id));
    m.insert("run_digest".into(), json!(sv(rec, "run_digest")));
    m.insert("recomputed_run_digest".into(), json!(recomputed));
    m.insert("source".into(), json!(source));
    m.insert("issues".into(), Value::Array(issues));
    let vd = dg(&Value::Object(m.clone()));
    m.insert("verify_digest".into(), json!(vd));
    Value::Object(m)
}

pub fn local_model_show_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err("NF-LMP-001", "local-model-show 请求必须是 JSON object"));
    }
    let root = req_root(req)?;
    let run_id = req.get("run_id").and_then(Value::as_str).or_else(|| req.get("id").and_then(Value::as_str)).map(str::trim).filter(|s| !s.is_empty())
        .ok_or_else(|| err_at("NF-LMP-001", "$.run_id", "缺必填字段 run_id（lr_<16hex>）"))?;
    if !run_id.starts_with("lr_") || run_id.len() != 19 {
        return Err(err_at("NF-LMP-001", "$.run_id", format!("run_id 非法：{run_id:?}（应为 lr_<16 位小写 hex>）")));
    }
    let p = root.join(RUNS_DIR).join(format!("{run_id}.json"));
    if !p.is_file() {
        return Err(err_at("NF-LMP-045", "$.run_id", format!("本地运行记录 {run_id} 不存在（{RUNS_DIR}/{run_id}.json 未找到）；先 nf local-model run 或用 nf local-model list 查看")).with_fix("用 nf local-model list --root D 查看已有运行记录；运行用 nf local-model run --provider ... --task-id ... --call-id ... --confirm --reason ..."));
    }
    let bytes = fs::read(&p).map_err(|e| err_at("NF-LMP-044", "$.run_id", format!("读取运行记录 {run_id} 失败：{e}")))?;
    let rec: Value = serde_json::from_slice(&bytes).map_err(|e| err_at("NF-LMP-044", "$.run_id", format!("运行记录 {run_id} 不是合法 JSON（被改/损坏）：{e}")).with_fix("不要手改 local-runs/*.json；重新 local-model run"))?;
    let report = verify_run_value(&rec, "stored", Some(run_id));
    if report.get("ok").and_then(Value::as_bool) != Some(true) {
        let first = report.get("issues").and_then(Value::as_array).and_then(|a| a.first()).cloned().unwrap_or(Value::Null);
        return Err(err_at("NF-LMP-044", sv(&first, "path"), format!("运行记录 {run_id} 复核不过：{}", sv(&first, "message"))).with_fix("不要手改 local-runs/*.json；用 nf local-model verify 查看 issues；重新 local-model run 生成新记录"));
    }
    self_check(RUN_SCHEMA_NAME, &rec)?;
    Ok((0, rec))
}

pub fn local_model_verify_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err("NF-LMP-001", "local-model-verify 请求必须是 JSON object"));
    }
    let report = if let Some(inline) = req.get("run") {
        verify_run_value(inline, "inline", None)
    } else {
        let root = req_root(req)?;
        let run_id = req.get("run_id").and_then(Value::as_str).or_else(|| req.get("id").and_then(Value::as_str)).map(str::trim).filter(|s| !s.is_empty())
            .ok_or_else(|| err_at("NF-LMP-001", "$.run_id", "缺必填字段 run_id（或给内联 run）"))?
            .to_string();
        if !run_id.starts_with("lr_") || run_id.len() != 19 {
            return Err(err_at("NF-LMP-001", "$.run_id", format!("run_id 非法：{run_id:?}（应为 lr_<16 位小写 hex>）")));
        }
        let p = root.join(RUNS_DIR).join(format!("{run_id}.json"));
        if !p.is_file() {
            return Err(err_at("NF-LMP-045", "$.run_id", format!("本地运行记录 {run_id} 不存在（{RUNS_DIR}/{run_id}.json 未找到）")).with_fix("用 nf local-model list 查看已有记录；先运行 nf local-model run"));
        }
        let bytes = fs::read(&p).map_err(|e| err_at("NF-LMP-044", "$.run_id", format!("读取运行记录 {run_id} 失败：{e}")))?;
        let rec: Value = serde_json::from_slice(&bytes).map_err(|e| err_at("NF-LMP-044", "$.run_id", format!("运行记录 {run_id} 不是合法 JSON（被改/损坏）：{e}")).with_fix("不要手改 local-runs/*.json；重新 local-model run"))?;
        verify_run_value(&rec, "stored", Some(&run_id))
    };
    self_check(RUN_VERIFY_SCHEMA_NAME, &report)?;
    Ok((0, report))
}

pub fn local_model_list_op(req: &Value) -> OpOutcome {
    if !req.is_object() {
        return Err(err("NF-LMP-001", "local-model-list 请求必须是 JSON object"));
    }
    let root = req_root(req)?;
    let dir = root.join(RUNS_DIR);
    let mut names: Vec<String> = Vec::new();
    if let Ok(rd) = fs::read_dir(&dir) {
        for e in rd.flatten() {
            let name = e.file_name().to_string_lossy().into_owned();
            if name.starts_with('.') || !name.ends_with(".json") {
                continue;
            }
            names.push(name);
        }
    }
    names.sort();
    let mut runs: Vec<Value> = Vec::new();
    let mut invalid: Vec<Value> = Vec::new();
    for name in &names {
        let stem = name.trim_end_matches(".json").to_string();
        let rel = format!("{RUNS_DIR}/{name}");
        let bytes = match fs::read(dir.join(name)) {
            Ok(b) => b,
            Err(e) => {
                invalid.push(json!({"path": rel, "run_id": stem, "code": "NF-LMP-044", "message": format!("运行记录不可读：{e}"), "fix": "恢复运行记录或删除损坏文件"}));
                continue;
            }
        };
        let rec: Value = match serde_json::from_slice(&bytes) {
            Ok(v) => v,
            Err(e) => {
                invalid.push(json!({"path": rel, "run_id": stem, "code": "NF-LMP-044", "message": format!("运行记录不是合法 JSON（被改/损坏）：{e}"), "fix": "不要手改 local-runs/*.json；重新 local-model run"}));
                continue;
            }
        };
        let report = verify_run_value(&rec, "stored", Some(&stem));
        if report.get("ok").and_then(Value::as_bool) == Some(true) {
            runs.push(json!({
                "run_id": sv(&rec, "run_id"), "provider_id": sv(&rec, "provider_id"), "mode": sv(&rec, "mode"), "model": sv(&rec, "model"),
                "task_id": sv(&rec, "task_id"), "task_digest": sv(&rec, "task_digest"), "context_call_id": sv(&rec, "context_call_id"),
                "context_digest": sv(&rec, "context_digest"), "output_digest": sv(&rec, "output_digest"), "status": sv(&rec, "status"),
                "at": sv(&rec, "at"), "by": sv(&rec, "by"), "duration_ms": rec.get("duration_ms").cloned().unwrap_or(json!(0)),
                "run_digest": sv(&rec, "run_digest")
            }));
        } else {
            let first = report.get("issues").and_then(Value::as_array).and_then(|a| a.first()).cloned().unwrap_or(Value::Null);
            invalid.push(json!({"path": rel, "run_id": stem, "code": sv(&first, "code"), "message": sv(&first, "message"), "fix": sv(&first, "fix")}));
        }
    }
    let list_digest = dg(&json!({"runs": runs, "invalid": invalid}));
    let out = json!({"schema": "nf-local-run-list/1", "count": runs.len(), "runs": runs, "invalid": invalid, "list_digest": list_digest});
    self_check(RUN_LIST_SCHEMA_NAME, &out)?;
    Ok((0, out))
}
