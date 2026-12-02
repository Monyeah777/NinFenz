//! 配方编译：nf-recipe/1 的 refs/overrides → 既有 graph-compile → nf-assembly-plan/2。
//! 配方不复制结构/正文；本 op 只是引用解析 + overrides 合并 + 调既有编译器。

use crate::error::{CoreError, OpOutcome};
use crate::ops::{req_value, usage};
use crate::schema::validate;
use serde_json::{json, Value};

fn recipe_error(recipe: &Value) -> Option<CoreError> {
    validate("nf-recipe", recipe).first().map(|issue| {
        CoreError::new("NF-E-002")
            .with_message(format!("配方不满足 nf-recipe/1: {}", issue.message))
            .at(issue.path.clone())
    })
}

fn check_ref(recipe: &Value, key: &str, artifact: &Value) -> Result<(), CoreError> {
    let want = recipe
        .get("refs")
        .and_then(|r| r.get(key))
        .and_then(|r| r.get("id"))
        .and_then(|v| v.as_str())
        .ok_or_else(|| usage(format!("recipe.refs.{key}.id 缺失")))?;
    let got = artifact
        .get("id")
        .and_then(|v| v.as_str())
        .ok_or_else(|| usage(format!("{key}.id 缺失")))?;
    if want != got {
        return Err(usage(format!(
            "recipe.refs.{key}.id={want} 与实际 {key}.id={got} 不一致"
        )));
    }
    Ok(())
}

pub fn recipe_compile(req: &Value) -> OpOutcome {
    let recipe = req_value(req, "recipe")?;
    if let Some(err) = recipe_error(recipe) {
        return Err(err);
    }
    let graph = req_value(req, "graph")?;
    check_ref(recipe, "graph", graph)?;
    let spec = match req.get("spec") {
        None | Some(Value::Null) => None,
        Some(v @ Value::Object(_)) => {
            check_ref(recipe, "spec", v)?;
            Some(v.clone())
        }
        Some(_) => return Err(usage("spec 必须是 object")),
    };

    let mut compiled_graph = graph.clone();
    if let Some(weights) = recipe
        .get("overrides")
        .and_then(|o| o.get("weights"))
        .and_then(|w| w.as_object())
    {
        let Some(target) = compiled_graph
            .get_mut("weights")
            .and_then(|w| w.as_object_mut())
        else {
            return Err(usage("graph.weights 必须是 object，才能应用 overrides.weights"));
        };
        for (k, v) in weights {
            target.insert(k.clone(), v.clone());
        }
    }

    let mut creq = json!({ "graph": compiled_graph });
    if let Some(spec) = spec {
        creq["spec"] = spec;
    }
    crate::ops::graph::graph_compile(&creq)
}

/// 配方校验：schema + 可选引用 id 对齐；输出 nf-validate-report/1。
pub fn recipe_validate(req: &Value) -> OpOutcome {
    use crate::ops::{maybe_fail, ref_id, req_value};
    let recipe = req_value(req, "recipe")?;
    let mut report = crate::report::Report::new("L0", recipe, "recipe", &ref_id(recipe, "id"));
    let issues = crate::schema::validate("nf-recipe", recipe);
    report.extend_schema_issues("NF-E-002", &issues);
    if !report.has_error() {
        for (key, actual) in [
            ("graph", req.get("graph")),
            ("spec", req.get("spec")),
        ] {
            if let Some(actual) = actual.filter(|v| !v.is_null()) {
                match check_ref(recipe, key, actual) {
                    Ok(()) => {}
                    Err(err) => report.error("NF-E-002", &format!("$.refs.{key}"), &err.message),
                }
            }
        }
    }
    Ok((0, report.to_value()))
}
