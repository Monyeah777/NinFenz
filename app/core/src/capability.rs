//! D3：会话能力授权（最小面）。
//!
//! 契约（`app/docs/CONTRACT.md` §5.18）：
//! - 能力注册表是 `protocol/capabilities.json`（op → 能力名）；**只有会落盘/改状态的 op 才发能力**，
//!   读 op 不在表里，也不需要授权；
//! - `nf-capability-grant/1` 显式列 `granted` / `denied`，默认拒绝，`denied` 压过 `granted`；
//! - `cap-check {grant, capability}`：未授权 → `NF-AUTH-001` (1)，未知能力 → `NF-E-003` (2)；
//!   决策里必须写清是「没授予」还是「被显式收回」，不合并成一句「拒绝」。

use crate::canonical::digest_value;
use crate::error::{CoreError, OpOutcome};
use crate::ops::{req_str, req_value};
use serde_json::{json, Value};
use std::collections::BTreeSet;
use std::sync::OnceLock;

const CAPABILITIES_JSON: &str = include_str!("../../../protocol/capabilities.json");

struct Registry {
    version: String,
    digest: String,
    names: BTreeSet<String>,
    by_op: std::collections::BTreeMap<String, String>,
}

fn registry() -> Result<&'static Registry, CoreError> {
    static R: OnceLock<Result<Registry, CoreError>> = OnceLock::new();
    R.get_or_init(|| {
        let v: Value =
            crate::canonical::parse_json_bytes(CAPABILITIES_JSON.as_bytes()).map_err(|e| {
                CoreError::new("NF-E-002")
                    .with_message(format!("capabilities.json 不是合法 JSON：{}", e.message))
                    .with_exit(3)
            })?;
        let version = v
            .get("version")
            .and_then(|x| x.as_str())
            .unwrap_or("")
            .to_string();
        if version.is_empty() {
            return Err(CoreError::new("NF-E-002")
                .with_message("capabilities.json 缺 version")
                .with_exit(3));
        }
        let map = v.get("capabilities").cloned().unwrap_or(json!({}));
        let mut by_op = std::collections::BTreeMap::new();
        let mut names = BTreeSet::new();
        for (op, cap) in map.as_object().into_iter().flatten() {
            let cap = cap.as_str().unwrap_or("").to_string();
            if cap.is_empty() {
                return Err(CoreError::new("NF-E-002")
                    .with_message(format!("capabilities.json 里 {op} 的能力名为空"))
                    .with_exit(3));
            }
            names.insert(cap.clone());
            by_op.insert(op.clone(), cap);
        }
        Ok(Registry {
            version,
            digest: digest_value(&v)?,
            names,
            by_op,
        })
    })
    .as_ref()
    .map_err(|e| e.clone())
}

fn is_read_capability(cap: &str) -> bool {
    cap == "read"
}

/// 判定：先看 denied（显式收回），再看 granted（含 `*` 通配）。
fn decide(grant: &Value, capability: &str) -> (bool, &'static str) {
    let strings = |key: &str| -> BTreeSet<String> {
        grant
            .get(key)
            .and_then(|v| v.as_array())
            .map(|a| {
                a.iter()
                    .filter_map(|v| v.as_str().map(|s| s.to_string()))
                    .collect()
            })
            .unwrap_or_default()
    };
    if grant
        .get("read_only")
        .and_then(|v| v.as_bool())
        .unwrap_or(false)
        && !is_read_capability(capability)
    {
        return (false, "read_only 会话不可执行写操作");
    }
    let granted = strings("granted");
    let denied = strings("denied");
    if denied.contains(capability) || denied.contains("*") {
        return (false, "被显式收回（denied 优先于 granted）");
    }
    if is_read_capability(capability) {
        return (true, "只读能力不需要授权");
    }
    if granted.contains(capability) {
        return (true, "会话显式授予");
    }
    if granted.contains("*") {
        return (true, "会话授予了通配能力");
    }
    (false, "会话未授予该能力（默认拒绝）")
}

pub fn capability_list(_req: &Value) -> OpOutcome {
    let r = registry()?;
    let names: Vec<Value> = r.names.iter().map(|n| Value::String(n.clone())).collect();
    let ops: Vec<Value> = r
        .by_op
        .iter()
        .map(|(op, cap)| json!({"op": op, "capability": cap}))
        .collect();
    Ok((
        0,
        json!({
            "schema": "nf-capabilities/1",
            "version": r.version,
            "digest": r.digest,
            "capabilities": names,
            "ops": ops,
            // V6-04：旧 cap list 薄视图也带同一 registry 身份（三面对照用）。
            "registry_digest": serde_json::from_str::<Value>(CAPABILITY_REGISTRY_JSON).ok()
                .and_then(|v| v.get("registry_digest").cloned()).unwrap_or(Value::Null),
            "registry_version": serde_json::from_str::<Value>(CAPABILITY_REGISTRY_JSON).ok()
                .and_then(|v| v.get("version").cloned()).unwrap_or(Value::Null),
        }),
    ))
}

/// 该 op 的写能力名；**读 op 不在注册表里，返回 `None`**。
///
/// 供只读执行器（`agent-plan-execute`）做"双重判定"：白名单之外，只要注册表里有能力就拒绝。
pub fn capability_of(op: &str) -> Option<String> {
    registry().ok().and_then(|r| r.by_op.get(op).cloned())
}

/// 供执行器复用的授权判定；调用方仍需先做 schema 自检。
pub fn allows(grant: &Value, capability: &str) -> bool {
    decide(grant, capability).0
}

pub fn cap_check(req: &Value) -> OpOutcome {
    let grant = req_value(req, "grant")?;
    let capability = req_str(req, "capability")?;
    let r = registry()?;
    if capability != "read" && !r.names.contains(capability) {
        return Err(crate::ops::usage(format!(
            "未知能力：{capability}（在册能力：{}）",
            r.names.iter().cloned().collect::<Vec<_>>().join(",")
        )));
    }
    let issues = crate::schema::validate("nf-capability-grant", grant);
    if !issues.is_empty() {
        return Err(CoreError::new("NF-E-002")
            .with_message(format!(
                "授权记录未通过 nf-capability-grant/1 自检: {}",
                crate::schema::first_issue_text(&issues)
            ))
            .with_exit(3));
    }
    let (allowed, reason) = decide(grant, capability);
    if !allowed {
        return Err(CoreError::new("NF-AUTH-001")
            .with_message(format!(
                "未授权能力 {capability}（会话 {}）：{reason}",
                grant.get("session").and_then(|v| v.as_str()).unwrap_or("?")
            ))
            .with_exit(1));
    }
    Ok((
        0,
        json!({
            "schema": "nf-cap-check/1",
            "allowed": true,
            "capability": capability,
            "reason": reason,
            "session": grant.get("session").cloned().unwrap_or(Value::Null),
            "actor": grant.get("actor").cloned().unwrap_or(Value::Null),
            "registry_version": r.version,
            "registry_digest": r.digest,
        }),
    ))
}


/// 四级策略 → 有效授权；危险档无免责声明时回退 Safe（不静默放行）。
pub fn agent_policy_resolve(req: &Value) -> OpOutcome {
    let policy = req_value(req, "policy")?;
    let issues = crate::schema::validate("nf-agent-policy", &policy);
    if !issues.is_empty() {
        return Err(CoreError::new("NF-E-002")
            .with_message(format!("策略不合 nf-agent-policy/1: {}", crate::schema::first_issue_text(&issues)))
            .with_exit(3));
    }
    let requested = req.get("profile").and_then(|v| v.as_str())
        .or_else(|| policy.get("default_profile").and_then(|v| v.as_str()))
        .unwrap_or("safe");
    let accepted = policy.get("disclaimer").and_then(|d| d.get("accepted")).and_then(|v| v.as_bool()).unwrap_or(false);
    let dangerous = requested == "power" || requested == "custom";
    let needs_disclaimer = dangerous && !accepted;
    let effective = if needs_disclaimer { "safe" } else { requested };
    let mut granted: Vec<String> = Vec::new();
    let mut denied: Vec<String> = Vec::new();
    let mut read_only = false;
    match effective {
        "balanced" => {
            granted.extend(["run", "export", "import", "edit", "audit", "ccos"].iter().map(|s| s.to_string()));
            denied.extend(["network", "system", "host", "credentials", "publish"].iter().map(|s| s.to_string()));
        }
        "power" => granted.push("*".to_string()),
        "custom" => {
            granted = policy.get("custom_granted").and_then(|v| v.as_array()).map(|a| a.iter().filter_map(|v| v.as_str().map(|s| s.to_string())).collect()).unwrap_or_default();
            denied = policy.get("custom_denied").and_then(|v| v.as_array()).map(|a| a.iter().filter_map(|v| v.as_str().map(|s| s.to_string())).collect()).unwrap_or_default();
        }
        _ => {
            read_only = true;
            denied.extend(["*"].iter().map(|s| s.to_string()));
        }
    }
    let session = req.get("session").and_then(|v| v.as_str()).unwrap_or("policy-session");
    let grant = json!({
        "schema": "nf-capability-grant/1",
        "session": session,
        "actor": {"kind": "ai", "id": "ccos"},
        "granted": granted,
        "denied": denied,
        "read_only": read_only
    });
    Ok((0, json!({
        "schema": "nf-agent-policy-resolved/1",
        "requested_profile": requested,
        "effective_profile": effective,
        "needs_disclaimer": needs_disclaimer,
        "os_scope": policy.get("os_scope").cloned().unwrap_or(json!("workspace")),
        "audit": if read_only { json!("off") } else { policy.get("audit").cloned().unwrap_or(json!("off")) },
        "evidence": policy.get("evidence").cloned().unwrap_or(json!(false)),
        "effective_grant": grant
    })))
}

const CAPABILITY_REGISTRY_JSON: &str = include_str!("../../capability-registry.json");

/// V6-04：统一能力注册表（只读）——返回 nf-capability-registry/1 原样（带 registry_digest）。
pub fn capability_registry_op(_req: &Value) -> OpOutcome {
    let v = crate::canonical::parse_json_bytes(CAPABILITY_REGISTRY_JSON.as_bytes())?;
    Ok((0, v))
}

/// V6-04：单条能力卡（只读）——entry + registry_digest/version。
pub fn capability_get_op(req: &Value) -> OpOutcome {
    let name = req_str(req, "name")?;
    let v = crate::canonical::parse_json_bytes(CAPABILITY_REGISTRY_JSON.as_bytes())?;
    let entries = v.get("entries").and_then(Value::as_array).cloned().unwrap_or_default();
    let entry = entries.iter().find(|e| e.get("name").and_then(Value::as_str) == Some(name));
    match entry {
        Some(e) => Ok((0, json!({
            "schema": "nf-capability-card/1",
            "name": name,
            "entry": e,
            "registry_version": v.get("version").cloned().unwrap_or(Value::Null),
            "registry_digest": v.get("registry_digest").cloned().unwrap_or(Value::Null)
        }))),
        None => Err(CoreError::new("NF-E-003")
            .with_message(format!("未知能力条目：{name}（用 capability-registry 看全部）"))
            .at("$.name")),
    }
}