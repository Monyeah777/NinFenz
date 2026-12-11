//! fulltext-search：D2 的检索地基（AND 语义、中文 bigram、limit/truncated）。

#[path = "common/mod.rs"]
mod common;

use common::*;
use serde_json::json;

fn docs() -> serde_json::Value {
    json!([
        {"id": "d_01", "title": "全文搜索", "text": "本文介绍全文搜索的实现：先切词再打分。"},
        {"id": "d_02", "title": "其它", "text": "这里没有相关词。"},
        {"id": "d_03", "title": "Rust 检索", "text": "fulltext search implementation in rust"}
    ])
}

#[test]
fn matches_single_english_word() {
    let out = run_ok(
        "fulltext-search",
        &json!({"documents": docs(), "query": "rust"}),
    );
    assert_eq!(out["schema"], "nf-search/1");
    let hits = out["hits"].as_array().unwrap();
    assert_eq!(hits.len(), 1, "只有 d_03 命中：{hits:?}");
    assert_eq!(hits[0]["id"], "d_03");
    assert!(hits[0]["score"].as_u64().unwrap() >= 1);
    assert_eq!(out["total"], 1);
    assert_eq!(out["truncated"], false);
}

#[test]
fn requires_all_query_terms() {
    let out = run_ok(
        "fulltext-search",
        &json!({"documents": docs(), "query": "全文 缺失"}),
    );
    assert_eq!(
        out["hits"].as_array().unwrap().len(),
        0,
        "AND 语义：缺一个词就不命中"
    );
    assert_eq!(out["total"], 0);
}

#[test]
fn chinese_bigram_matches_without_segmenter() {
    // "搜索" 是 "全文搜索" 的 bigram；query 只给 "搜索" 也应命中 d_01。
    let out = run_ok(
        "fulltext-search",
        &json!({"documents": docs(), "query": "搜索"}),
    );
    let ids: Vec<&str> = out["hits"]
        .as_array()
        .unwrap()
        .iter()
        .map(|h| h["id"].as_str().unwrap())
        .collect();
    assert_eq!(ids, vec!["d_01"], "中文 bigram 命中：{ids:?}");
    let snippet = out["hits"][0]["snippet"].as_str().unwrap();
    assert!(snippet.contains("搜索"), "snippet 应围绕命中词：{snippet}");
}

#[test]
fn limit_truncates_but_total_is_real() {
    let many = json!([
        {"id": "d_01", "text": "rust 第一篇"},
        {"id": "d_02", "text": "rust 第二篇"},
        {"id": "d_03", "text": "rust 第三篇"}
    ]);
    let out = run_ok(
        "fulltext-search",
        &json!({"documents": many, "query": "rust", "limit": 1}),
    );
    assert_eq!(out["hits"].as_array().unwrap().len(), 1);
    assert_eq!(out["truncated"], true, "total > limit 时必须标记截断");
    assert!(out["total"].as_u64().unwrap() >= 2, "total 是真实命中数");
}

#[test]
fn empty_query_or_empty_documents_yields_empty_hits() {
    let empty_query = run_ok(
        "fulltext-search",
        &json!({"documents": docs(), "query": "  "}),
    );
    assert_eq!(empty_query["hits"].as_array().unwrap().len(), 0);
    assert_eq!(empty_query["total"], 0);
    assert_eq!(empty_query["truncated"], false);

    let empty_docs = run_ok(
        "fulltext-search",
        &json!({"documents": [], "query": "rust"}),
    );
    assert_eq!(empty_docs["hits"].as_array().unwrap().len(), 0);
    assert_eq!(empty_docs["total"], 0);
}

#[test]
fn rejects_bad_documents_shape() {
    run_err(
        "fulltext-search",
        &json!({"documents": "nope", "query": "x"}),
        2,
        "NF-E-003",
    );
    run_err(
        "fulltext-search",
        &json!({"documents": [{"title": "t", "text": "body"}], "query": "body"}),
        2,
        "NF-E-003",
    );
}
