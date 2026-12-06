#!/usr/bin/env python3
"""v4 扩展册的可复跑探针（单一实现，pytest 与验收脚本共用）。

判据来源：`.nf-logs/research/NF-APP-生产优先大方案-v4-功能扩展册-2026-12-02.md`。
每个探针只经**真实 release 核心**（nf-app-core）跑本地 op，不联网、不 mock 结果；
Kotlin/Compose 侧的单元格由 JVM 单测守，本模块不冒充。

跑（独立）：python app/scripts/v4_probes.py
被 pytest：app/tests/test_v4_capabilities.py 直接导入 PROBES。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "app" / "cli"))

from nf_app.paths import core_candidates  # noqa: E402

FIXED_AT = "2026-12-06T00:00:00Z"


def find_core() -> Path:
    for p in core_candidates():
        if p.is_file():
            return p
    raise RuntimeError("找不到 nf-app-core（先 cargo build --release）")


CORE = find_core()


def call(op: str, req: dict) -> dict:
    """调 core op；失败抛 RuntimeError（带错误码）。"""
    env = os.environ.copy()
    for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        env.pop(k, None)
    p = subprocess.run(
        [str(CORE), op, "--in", "-"],
        input=json.dumps(req, ensure_ascii=False).encode("utf-8"),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        timeout=120,
        check=False,
    )
    try:
        out = json.loads(p.stdout.decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"{op} 输出不是 JSON: {p.stdout[:200]!r} / {p.stderr[:200]!r}") from exc
    if p.returncode != 0 or not out.get("ok"):
        err = out.get("error") or {}
        raise RuntimeError(f"{op} exit={p.returncode} {err.get('code')}: {err.get('message')}")
    return out["result"]


def call_raw(op: str, req: dict) -> tuple[int, dict]:
    env = os.environ.copy()
    for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        env.pop(k, None)
    p = subprocess.run(
        [str(CORE), op, "--in", "-"],
        input=json.dumps(req, ensure_ascii=False).encode("utf-8"),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        timeout=120,
        check=False,
    )
    out = json.loads(p.stdout.decode("utf-8"))
    return p.returncode, out


def _draft(text: str = "# 开篇\n\n夜里的灯灭了。\n\n## 转折\n\n她回头看了一眼。\n\n## 收束\n\n风停了。") -> dict:
    return call("draft-create", {"title": "v4 探针", "text": text})


# ---------------------------------------------------------------- A 创作面

def probe_draft_block_ops() -> dict:
    """A4 MVP：标题/段落/列表/引用/代码可编辑，块操作确定。"""
    d = _draft()
    assert d["schema"] == "nf-draft/1"
    types = {b["type"] for b in d["blocks"]}
    assert {"heading", "paragraph"} <= types, types
    before = d["digest"]
    d2 = call("draft-block-op", {"draft": d, "op": "insert", "index": 1,
                                "block": {"id": "b_x", "type": "quote", "text": "引用一句"}})
    assert d2["digest"] != before
    assert any(b["id"] == "b_x" for b in d2["blocks"])
    d3 = call("draft-block-op", {"draft": d2, "op": "update", "block_id": "b_x",
                                "block": {"type": "list", "text": "列表项"}})
    assert next(b for b in d3["blocks"] if b["id"] == "b_x")["type"] == "list"
    d4 = call("draft-block-op", {"draft": d3, "op": "move", "block_id": "b_x", "index": 0})
    assert d4["blocks"][0]["id"] == "b_x"
    d5 = call("draft-block-op", {"draft": d4, "op": "delete", "block_id": "b_x"})
    assert all(b["id"] != "b_x" for b in d5["blocks"])
    # 同输入同字节（确定性）
    assert call("draft-create", {"title": "v4 探针", "text": "# 开篇\n\n夜里的灯灭了。\n\n## 转折\n\n她回头看了一眼。\n\n## 收束\n\n风停了。"})["digest"] == before
    return {"ops": ["insert", "update", "move", "delete"], "blocks": len(d["blocks"])}


def probe_a2_first_draft() -> dict:
    """A2 MVP：粘贴素材→切片→大纲→可编辑首稿→成品（全离线，无 AI）。"""
    lines = [
        "灯灭之后",
        "夜里的灯灭了。她站在门口，听见风从楼道尽头涌上来。",
        "她想起父亲说过，停电的时候不要回头。",
        "可她回头了。走廊尽头站着一个影子，手里提着一盏旧灯。",
        "影子说：灯还亮着，跟我走。",
    ]
    text = chr(10).join(lines)
    z = call("zero-slice", {"text": text})
    assert z["sections"], "切片必须有章节"
    draft = call("draft-create", {"title": "首稿", "text": text})
    assert draft["schema"] == "nf-draft/1" and draft["blocks"]
    draft = call("draft-block-op", {"draft": draft, "op": "insert", "index": 0,
                                 "block": {"id": "b_new", "type": "heading", "text": "一、灯灭", "level": 2}})
    outline = call("outline-suggest", {"draft": draft, "max_sections": 6})
    assert outline["outline"], "必须有可应用大纲"
    applied = call("outline-apply", {"draft": draft, "outline": outline["outline"], "reorder": True})
    assert applied.get("outline"), "大纲要落进草稿"
    assembled = call("quick-assemble", {"draft": applied})
    assert len(assembled["markdown"]) >= len(text) // 2, "首稿要能装配成成品"
    return {"slices": len(z["sections"]), "blocks": len(draft["blocks"]),
            "outline": len(outline["outline"]), "chars": len(assembled["markdown"])}


def probe_outline_flow() -> dict:
    """A3 MVP/V1：先结构后正文——大纲建议 + 应用重排。"""
    d = _draft()
    sug = call("outline-suggest", {"draft": d, "max_sections": 8})
    assert sug["schema"] == "nf-outline-suggest/1"
    assert sug["outline"], "大纲不能为空"
    assert 0 <= sug["coverage"]["percent"] <= 100
    applied = call("outline-apply", {"draft": d, "outline": sug["outline"], "reorder": True})
    assert applied["schema"] == "nf-draft/1"
    assert applied.get("outline"), "应用大纲后草稿带 outline"
    return {"sections": len(sug["outline"]), "coverage": sug["coverage"]["percent"]}


def probe_zero_slice() -> dict:
    """A2 MVP：粘贴→切片（无 AI 结构化起稿的地基）。"""
    text = "标题\n\n第一段讲灯灭了。\n\n第二段讲她回头。\n\n第三段讲风停了。"
    z = call("zero-slice", {"text": text})
    assert z["sections"], "切片必须产出章节"
    assert 0 <= z["coverage"] <= 100
    assert isinstance(z["title"], str) and z["title"]
    return {"sections": len(z["sections"]), "coverage": z["coverage"]}


def probe_quick_assemble() -> dict:
    """B1 MVP：草稿→spec→plan→assemble 一步出成品。"""
    d = _draft()
    r = call("quick-assemble", {"draft": d})
    assert r["markdown"].strip(), "装配结果不能为空"
    assert r["plan"]["schema"].startswith("nf-assembly-plan/")
    assert r["spec"]["schema"] == "nf-md-spec/1"
    return {"markdown_chars": len(r["markdown"]), "plan": r["plan"]["schema"]}


def probe_draft_to_spec() -> dict:
    """A3/A8：草稿投影为 Spec（结构真源），不复制正文。"""
    d = _draft()
    spec = call("draft-to-spec", {"draft": d})
    assert spec["schema"] == "nf-md-spec/1"
    assert spec["sections"], "投影必须给节"
    joined = json.dumps(spec, ensure_ascii=False)
    assert "夜里的灯灭了" not in joined, "Spec 不应复制正文"
    return {"sections": len(spec["sections"]), "slots": len(spec.get("slots") or [])}


def probe_variant_build() -> dict:
    """B4 MVP：一份内容多形态（≥3 形态，不丢事实）。"""
    d = _draft()
    v = call("variant-build", {"draft": d, "forms": ["summary", "qa", "cards", "outline"]})
    assert v["schema"] == "nf-variant/1"
    assert len(v["variants"]) >= 3
    assert v["base_digest"] == d["digest"]
    return {"forms": [x["kind"] for x in v["variants"]]}


def probe_draft_diff() -> dict:
    """A9 MVP/V1：任意两版可 diff。"""
    d = _draft()
    d2 = call("draft-block-op", {"draft": d, "op": "update", "block_id": d["blocks"][1]["id"],
                                "block": {"type": "paragraph", "text": "改过的段落"}})
    diff = call("draft-diff", {"from": d, "to": d2})
    assert diff["schema"] == "nf-draft-diff/1"
    assert any(c["op"] == "changed" for c in diff["changes"]), diff["changes"]
    return {"changes": len(diff["changes"])}


def probe_draft_merge() -> dict:
    """A9/B6：三路合并，冲突可见。"""
    d = _draft()
    ours = call("draft-block-op", {"draft": d, "op": "update", "block_id": d["blocks"][1]["id"],
                                  "block": {"type": "paragraph", "text": "我们的改法"}})
    theirs = call("draft-block-op", {"draft": d, "op": "update", "block_id": d["blocks"][1]["id"],
                                    "block": {"type": "paragraph", "text": "他们的改法"}})
    m = call("draft-merge", {"base": d, "ours": ours, "theirs": theirs})
    assert m["schema"] == "nf-draft-merge/1"
    assert m["draft"]["schema"] == "nf-draft/1"
    assert m["conflicts"], "同一块两边改必须报冲突"
    return {"conflicts": len(m["conflicts"])}


def probe_quality_lite() -> dict:
    """B7 MVP：规则型检查，只建议不阻断。"""
    dup = "这是一句足够长、会被重复检测抓到的示例句子。"
    d = call("draft-create", {"title": "质量", "text": f"# 一\n\n{dup}\n\n{dup}\n\n{dup}"})
    q = call("quality-lite", {"draft": d})
    assert q["schema"] == "nf-quality-lite/1"
    assert q["blocking"] is False
    assert q.get("issues"), "重复文本应给建议"
    return {"issues": len(q["issues"])}


def probe_reader_render() -> dict:
    """C4 MVP：写完能读（目录+统计，只读）。"""
    d = _draft()
    r = call("reader-render", {"draft": d})
    assert r["schema"] == "nf-reader/1"
    assert r["toc"], "阅读页必须有目录"
    assert r["stats"]["blocks"] == len(d["blocks"])
    return {"toc": len(r["toc"]), "blocks": r["stats"]["blocks"]}


def probe_fulltext_search() -> dict:
    """D2 MVP/V1：中文二元组检索 + 标题权重。"""
    docs = [
        {"id": "d1", "title": "灯光", "text": "夜里的灯灭了，她回头。"},
        {"id": "d2", "title": "风", "text": "风停了，灯还亮着。"},
    ]
    r = call("fulltext-search", {"documents": docs, "query": "灯"})
    assert r["schema"] == "nf-search/1"
    assert [h["id"] for h in r["hits"]][0] == "d1", r["hits"]
    assert "snippet" in r["hits"][0]
    assert r["total"] == len(r["hits"])
    return {"hits": [h["id"] for h in r["hits"]]}


def probe_export_preset() -> dict:
    """B10 MVP：md/docx/zip 预设导出，逐文件 sha256。"""
    base = ROOT / "app" / "core" / "target"
    base.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="nf-v4-export-", dir=base) as td:
        d = _draft()
        out = Path(td) / "out"
        out.mkdir()
        r = call("export-preset", {"draft": d, "preset": "longform", "out_dir": str(out)})
        assert r["schema"] == "nf-export-preset/1"
        ok = [f for f in r["files"] if f["status"] == "ok"]
        assert len(ok) >= 2, r["files"]
        for f in ok:
            for name in f["files"]:
                assert len(f["sha256"][name]) == 64
                assert (out / name).is_file()
        manifest = json.loads((out / "preset.manifest.json").read_text(encoding="utf-8"))
        assert manifest.get("files"), "导出包要有 manifest"
        # B10 V2 / C7 V2：同输入同字节——换目录再导一次，逐文件 sha256 必须一致。
        out2 = Path(td) / "out2"
        out2.mkdir()
        r2 = call("export-preset", {"draft": d, "preset": "longform", "out_dir": str(out2)})
        digests = {f["format"]: f["sha256"] for f in r["files"]}
        digests2 = {f["format"]: f["sha256"] for f in r2["files"]}
        assert digests == digests2, "同输入两次导出必须逐字节一致"
        return {"formats": [f["format"] for f in ok], "platform": r["platform"], "deterministic": True}


def probe_series_plan() -> dict:
    """B5 MVP：配方+输入→队列（10 份，全 queued，不执行）。"""
    inputs = [{"label": f"case-{i}", "values": {"topic": f"主题{i}"}} for i in range(10)]
    s = call("series-plan", {"title": "批量", "recipe_id": "demo", "inputs": inputs})
    assert s["schema"] == "nf-series/1"
    assert len(s["jobs"]) == 10
    assert {j["state"] for j in s["jobs"]} == {"queued"}
    return {"jobs": len(s["jobs"])}


def probe_plan_solve() -> dict:
    """B2/A3 V2：约束求解（可满足 + unsat core）。"""
    slots = ["cap-a", "cap-b"]
    modules = [
        {"id": "m1", "provides": ["cap-a"], "cost": 1},
        {"id": "m2", "provides": ["cap-b"], "cost": 1},
    ]
    r = call("plan-solve", {"slots": slots, "modules": modules})
    assert r["schema"] == "nf-plan-result/1"
    assert r["satisfiable"] is True and r["selected"] == ["m1", "m2"]
    assert r["fills"] == {"cap-a": "m1", "cap-b": "m2"}
    bad = call("plan-solve", {"slots": slots, "modules": [{"id": "m1", "provides": ["cap-a"]}]})
    assert bad["satisfiable"] is False
    assert bad.get("unsat_core"), "不可满足要给 unsat_core"
    return {"satisfiable": True, "unsat": bad["unsat_core"]}


def probe_migrate_plan() -> dict:
    """D4 MVP：schema/迁移计划（旧文档→新 schema）。"""
    r = call("migrate-plan", {"from_schema": "nf-doc/1", "to_schema": "nf-sdir/1"})
    assert r["schema"] == "nf-migration/1"
    plan = r["plan"]
    assert plan["schema"] == "nf-migration/1" and plan["steps"]
    assert plan["reversible"] is False
    return {"steps": len(plan["steps"]), "losses": len(plan["losses"])}


def probe_agent_plan_check() -> dict:
    """D1 MVP：自然语言生产的计划先行 + 只读工具白名单校验。"""
    plan = {
        "schema": "nf-agent-plan/1",
        "id": "ap_v4-probe",
        "goal": "检查草稿质量",
        "mode": "co_pilot",
        "budget": {"max_steps": 3, "max_tokens": 1000, "max_seconds": 60},
        "permissions": {"profile": "co_pilot", "scopes": ["draft"]},
        "status": "planned",
        "steps": [{"id": "s1", "tool": "quality_check", "args": {},
                   "effect": "read", "risk": "R0", "reversible": True}],
    }
    r = call("agent-plan-check", {"plan": plan})
    assert r["schema"] == "nf-agent-plan-check/1"
    assert r["summary"]["steps"] == 1
    return {"verdict": r.get("verdict"), "steps": r["summary"]["steps"]}


def probe_budget_check() -> dict:
    """B8 MVP/V1：预算检查。"""
    budget = {
        "schema": "nf-budget/1", "name": "v4-probe", "policy": "fail",
        "limits": {"seconds": 10, "peak_mb": 256, "pages": 100, "blocks": 1000},
        "observed": {"seconds": 1, "peak_mb": 64, "pages": 10, "blocks": 100},
    }
    r = call("budget-check", {"budget": budget})
    assert r["schema"] == "nf-budget/1"
    assert r["ok"] is True, r

    over = json.loads(json.dumps(budget))
    over["observed"]["seconds"] = 99
    code, env = call_raw("budget-check", {"budget": over})
    assert code == 1 and env["ok"] is False and env["result"]["ok"] is False, (code, env)
    return {"within": True, "over_exit": code}


def probe_capability_list() -> dict:
    """D6 V2：能力化权限注册表。"""
    r = call("capability-list", {})
    assert r["schema"] == "nf-capabilities/1"
    assert r["capabilities"], "能力注册表不能为空"
    assert r["ops"], "能力表要能映射到 op"
    # 默认拒绝 + 显式授权：能力化权限必须两端都成立。
    def grant(granted: list[str], denied: list[str] = []) -> dict:
        return {"schema": "nf-capability-grant/1", "session": "s1",
                "actor": {"kind": "ai", "id": "v4-probe"}, "granted": granted, "denied": denied}

    code_denied, env_denied = call_raw("cap-check", {"grant": grant([]), "capability": "edit"})
    assert code_denied == 1 and env_denied["error"]["code"] == "NF-AUTH-001", env_denied
    allowed = call("cap-check", {"grant": grant(["edit"]), "capability": "edit"})
    assert allowed["allowed"] is True, allowed
    code_revoked, env_revoked = call_raw("cap-check", {"grant": grant(["edit"], ["edit"]), "capability": "edit"})
    assert code_revoked == 1 and env_revoked["error"]["code"] == "NF-AUTH-001", "显式收回必须压过授权"
    return {"capabilities": len(r["capabilities"]), "ops": len(r["ops"]),
            "default_deny": True}


PROBES: dict[str, callable] = {
    "a2_first_draft": probe_a2_first_draft,
    "draft_block_ops": probe_draft_block_ops,
    "outline_flow": probe_outline_flow,
    "zero_slice": probe_zero_slice,
    "quick_assemble": probe_quick_assemble,
    "draft_to_spec": probe_draft_to_spec,
    "variant_build": probe_variant_build,
    "draft_diff": probe_draft_diff,
    "draft_merge": probe_draft_merge,
    "quality_lite": probe_quality_lite,
    "reader_render": probe_reader_render,
    "fulltext_search": probe_fulltext_search,
    "export_preset": probe_export_preset,
    "series_plan": probe_series_plan,
    "plan_solve": probe_plan_solve,
    "migrate_plan": probe_migrate_plan,
    "agent_plan_check": probe_agent_plan_check,
    "budget_check": probe_budget_check,
    "capability_list": probe_capability_list,
}


def run_all(only: list[str] | None = None) -> dict:
    results = {}
    for name, fn in PROBES.items():
        if only and name not in only:
            continue
        try:
            results[name] = {"ok": True, "detail": fn()}
        except Exception as exc:  # noqa: BLE001
            results[name] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    return results


if __name__ == "__main__":
    out = run_all()
    failed = [k for k, v in out.items() if not v["ok"]]
    print(json.dumps({"schema": "nf-v4-probes/1", "results": out,
                      "summary": {"probes": len(out), "failed": failed}}, ensure_ascii=False))
    sys.exit(1 if failed else 0)
