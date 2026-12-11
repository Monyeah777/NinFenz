"""creator-pack：内容交付产线包（长文 / 图文卡片 / 问答）生成器。

用法（仓库根）：
    python app/cli/tools/creator_pack.py            # 生成到 android assets
    python app/cli/tools/creator_pack.py --check    # 只校验（不写盘）

纪律：assets 里的 creator-pack 是产物，本文件是唯一来源；改包先改这里再重跑。
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve()
TOOLS_DIR = HERE.parent
CLI_DIR = HERE.parents[1]
sys.path.insert(0, str(CLI_DIR))
sys.path.insert(0, str(TOOLS_DIR))

from fixtures_common import _write_lf  # noqa: E402
from nf_app.canonical import canonical_text, digest  # noqa: E402
from nf_app.pack import compute_items, tree_digest  # noqa: E402

REPO = CLI_DIR.parents[1]
DEFAULT_OUT = REPO / "app" / "android" / "app" / "src" / "main" / "assets" / "creator-pack"

PACK_ID = "creator-pack"
PACK_VERSION = "1.2.0"

TONE = "# 语气规范（多规格共用）\n\n- 具体优先：先给事实，再给判断\n- 不喊口号，不用感叹号堆情绪\n- 每节开头一句话结论\n"

SOURCE_SAMPLE = """# 素材样例：客户简报（可直接替换成你的草稿）

产品：一款能给旧手机续命的电池管理 App。
目标人群：25-35 岁、手机用了两年以上、换机预算有限的人。
核心事实：后台自启减少 62%；夜间待机耗电从 8% 降到 3%；不申请网络权限。
用户原话：「不是不想换，是这个月真没预算。」
可讲角度：省钱、隐私、可持续；不要讲参数堆砌。
行动：评论区留言「机型 + 用了几年」。
"""


def creator_protocol() -> dict:
    return {
        "schema": "nf-protocol-pack/1",
        "id": "creator-protocol",
        "version": "1.0.0",
        "title": "创作者交付协议",
        "proto_version": 1,
        "clauses": [
            {"id": "C-001", "title": "事实与推断分离", "level": "MUST",
             "text": "凡是可核事实必须标注来源；判断句不得写成事实句：{{F-001}}",
             "enabled": True, "fields": ["F-001"],
             "source": {"path": "01_核心协议.md", "anchor": "§事实"}},
            {"id": "C-002", "title": "不编造数据", "level": "MUST",
             "text": "不得虚构数字、案例、用户原话；没有素材就不写：{{F-002}}",
             "enabled": True, "fields": ["F-002"]},
            {"id": "C-003", "title": "来源可追溯", "level": "SHOULD",
             "text": "引用外部素材时给出可追溯标识：{{F-003}}",
             "enabled": True, "fields": ["F-003"]},
            {"id": "C-004", "title": "AI 协作声明", "level": "MUST",
             "text": "交付物末节必须包含 AI 协作与人工复核声明：{{F-004}}",
             "enabled": True, "fields": ["F-004"]},
        ],
        "fields": [
            {"id": "F-001", "clause": "C-001", "label": "事实来源", "type": "text", "required": True},
            {"id": "F-002", "clause": "C-002", "label": "素材边界", "type": "text", "required": True},
            {"id": "F-003", "clause": "C-003", "label": "引用标识", "type": "text", "required": False},
            {"id": "F-004", "clause": "C-004", "label": "协作声明", "type": "text", "required": True},
        ],
        "rules": [
            {"id": "R-001", "expr": {"op": "exists", "field": "F-001"}, "severity": "error",
             "message": "事实来源必填", "fix": "补 F-001：标注事实来自哪份素材"},
            {"id": "R-002", "expr": {"op": "exists", "field": "F-004"}, "severity": "error",
             "message": "AI 协作声明必填", "fix": "补 F-004：写明哪几节由 AI 起草、谁复核"},
        ],
        "examples": [
            {"id": "EX-01", "title": "客户简报改多形态", "keywords": ["多规格装配", "接单"],
             "body": "同一份客户简报 → 长文 / 图文卡片 / 问答；事实只写简报里的，判断句单独成句。"}
        ],
        "compat": {"protocol_min": 1, "protocol_max": 1, "app_min": "0.1.0"},
        "migrations": [],
    }


PIPELINE_ID = "content-assembly-pipeline"


def _module(mid, title, kind, blocks, assets, template, constraints=None):
    """nf-module/1 声明：模块是装配的一等公民（accepts 决定它能不能挂在这条管线上）。"""
    doc = {
        "schema": "nf-module/1",
        "id": mid,
        "version": "1.0.0",
        "title": title,
        "kind": kind,
        "accepts": {"pipelines": [PIPELINE_ID, "*"], "assets": assets},
        "emits": {"blocks": blocks},
        "template": template,
    }
    if constraints:
        doc["constraints"] = constraints
    return doc


def pack_modules() -> list[dict]:
    """随包模块：图里引用的 mod-slice/mod-gate 必须在包里真的有声明，否则引用悬空。"""
    assets = ["report", "transcript", "dataset"]
    n = chr(10)
    return [
        _module("mod-slice", "素材切片", "paragraph", ["paragraph", "list"], assets,
                "{{SLT-01}}", ["每片不超过 800 字", "保留原始顺序"]),
        _module("mod-gate", "本地质检门", "section", ["list"], ["report"],
                "- {{SLT-01}}", ["逐条列出未通过项", "无问题写「未发现」"]),
        _module("mod-brief", "简报体", "section", ["section", "paragraph"], ["report"],
                "## 结论" + n + n + "{{SLT-01}}" + n + n + "## 要点" + n + n + "{{SLT-02}}" + n,
                ["结论在前三行", "要点不超过 5 条"]),
        _module("mod-longform", "长文分节", "section", ["section", "paragraph"], assets,
                "## {{SLT-01}}" + n + n + "{{SLT-02}}" + n, ["每节先给判断再给论据"]),
        _module("mod-cards", "图文卡片", "section", ["section", "list"], ["report"],
                "### {{SLT-01}}" + n + n + "{{SLT-02}}" + n, ["单卡不超过 120 字"]),
        _module("mod-qa", "问答体", "section", ["section", "list"], assets,
                "**问：{{SLT-01}}**" + n + n + "答：{{SLT-02}}" + n, ["答案直接，不复述问题"]),
        _module("mod-table", "数据表", "data", ["table"], ["dataset", "report"],
                "| 指标 | 值 |" + n + "|---|---|" + n + "| {{SLT-01}} | {{SLT-02}} |" + n,
                ["列数 2–6", "首行必须是表头"]),
        _module("mod-checklist", "清单体", "section", ["list"], assets,
                "- [ ] {{SLT-01}}", ["每条可勾选", "不超过 12 条"]),
    ]


def content_graph() -> dict:
    # v2：执行器/召回/替换都以 plan/2 为一等输入；随包图若停在 v1，新链路在默认产物上不可用。
    return {
        "schema": "nf-pipeline-graph/2",
        "id": "content-assembly-pipeline",
        "version": "1.0.0",
        "title": "内容装配管线",
        "mode": "pro",
        "nodes": [
            {"id": "N01", "kind": "stage", "title": "素材", "ports": {"in": [], "out": ["text"]}},
            {"id": "N02", "kind": "module", "title": "切片", "module_ref": {"id": "mod-slice", "version": "1.0.0"},
             "ports": {"in": ["text"], "out": ["sections"]}},
            {"id": "N03", "kind": "stage", "title": "装配", "ports": {"in": ["sections"], "out": ["draft"]}},
            {"id": "N04", "kind": "module", "title": "本地质检", "module_ref": {"id": "mod-gate", "version": "1.0.0"},
             "ports": {"in": ["draft"], "out": ["checked"]}},
            {"id": "N05", "kind": "gate", "title": "交付门",
             "gate": {"prompt": "确认交付前已自检（错别字/事实/来源）？", "block_on": "always"},
             "ports": {"in": ["checked"], "out": ["deliverable"]}},
        ],
        "edges": [
            {"id": "E01", "from": "N01", "to": "N02", "from_port": "text", "to_port": "text", "type": "data"},
            {"id": "E02", "from": "N02", "to": "N03", "from_port": "sections", "to_port": "sections", "type": "data"},
            {"id": "E03", "from": "N03", "to": "N04", "from_port": "draft", "to_port": "draft", "type": "data"},
            {"id": "E04", "from": "N04", "to": "N05", "from_port": "checked", "to_port": "checked", "type": "data"},
        ],
        "weights": {"N01": 20, "N02": 40, "N03": 50, "N04": 60},
        "params": {"tone": "具体"},
        "settings": {"required_stages": ["N01", "N03"], "seed": 42,
                     "budget": {"max_tokens": 6000, "max_chars": 18000}},
    }


def _slot(sid, name, section, kind, required, constraints, budget_chars, examples=None, acceptance=None):
    return {
        "id": sid, "name": name, "section": section, "kind": kind, "required": required,
        "constraints": constraints, "examples": examples or [],
        "acceptance": acceptance or [], "budget": {"max_chars": budget_chars},
    }


def _spec(spec_id, title, protocol_digest, sections, slots, acceptance):
    return {
        "schema": "nf-md-spec/1",
        "id": spec_id,
        "title": title,
        "domain": "内容交付",
        "version": "1.0.0",
        "heading_level": 2,
        "sections": sections,
        "slots": slots,
        "constraints": [],
        "acceptance": acceptance,
        "references": [{"kind": "protocol", "ref": "creator-protocol", "digest": protocol_digest}],
    }


def longform_spec(protocol_digest: str) -> dict:
    sections = [
        {"id": "SEC-01", "title": "标题", "order": 1, "required": True, "slots": ["SLT-01"]},
        {"id": "SEC-02", "title": "导语", "order": 2, "required": True, "slots": ["SLT-02"]},
        {"id": "SEC-03", "title": "正文", "order": 3, "required": True, "slots": ["SLT-03"]},
        {"id": "SEC-04", "title": "结尾行动", "order": 4, "required": True, "slots": ["SLT-04"]},
        {"id": "SEC-05", "title": "来源与声明", "order": 5, "required": True, "slots": ["SLT-05"]},
    ]
    slots = [
        _slot("SLT-01", "标题", "SEC-01", "text", True,
              [{"op": "min_chars", "value": 8}, {"op": "max_chars", "value": 30}, {"op": "non_empty"}], 30),
        _slot("SLT-02", "导语", "SEC-02", "text", True,
              [{"op": "min_chars", "value": 80}, {"op": "max_chars", "value": 200}], 200),
        _slot("SLT-03", "正文分节", "SEC-03", "text", True,
              [{"op": "min_chars", "value": 600}, {"op": "max_chars", "value": 2000}], 2000),
        _slot("SLT-04", "结尾行动", "SEC-04", "text", True,
              [{"op": "max_chars", "value": 200}, {"op": "non_empty"}], 200),
        _slot("SLT-05", "来源与声明", "SEC-05", "text", True,
              [{"op": "max_chars", "value": 400}], 400),
    ]
    acceptance = [
        {"id": "A-01", "description": "标题与导语合计不超 230 字，导语必须一句话说清读者能得到什么", "severity": "error"},
        {"id": "A-02", "description": "正文事实句必须来自素材，判断句不得写成事实", "severity": "error"},
    ]
    return _spec("spec-longform", "长文", protocol_digest, sections, slots, acceptance)


def cards_spec(protocol_digest: str) -> dict:
    sections = [
        {"id": "SEC-01", "title": "开头钩子", "order": 1, "required": True, "slots": ["SLT-01"]},
        {"id": "SEC-02", "title": "要点清单", "order": 2, "required": True, "slots": ["SLT-02"]},
        {"id": "SEC-03", "title": "标签", "order": 3, "required": True, "slots": ["SLT-03"]},
        {"id": "SEC-04", "title": "行动号召", "order": 4, "required": True, "slots": ["SLT-04"]},
    ]
    slots = [
        _slot("SLT-01", "钩子", "SEC-01", "text", True,
              [{"op": "min_chars", "value": 15}, {"op": "max_chars", "value": 60}], 60),
        _slot("SLT-02", "要点清单", "SEC-02", "list", True,
              [{"op": "min_chars", "value": 150}, {"op": "max_chars", "value": 600}], 600),
        _slot("SLT-03", "标签", "SEC-03", "text", True,
              [{"op": "max_chars", "value": 100}, {"op": "starts_with", "value": "#"}], 100),
        _slot("SLT-04", "行动号召", "SEC-04", "text", True,
              [{"op": "max_chars", "value": 80}], 80),
    ]
    acceptance = [
        {"id": "A-01", "description": "钩子 3 行以内，第一行必须是读者困境", "severity": "error"},
        {"id": "A-02", "description": "要点 3-6 条，每条都要有可执行动作", "severity": "warn"},
    ]
    return _spec("spec-cards", "图文卡片", protocol_digest, sections, slots, acceptance)


def qa_spec(protocol_digest: str) -> dict:
    sections = [
        {"id": "SEC-01", "title": "结论先行", "order": 1, "required": True, "slots": ["SLT-01"]},
        {"id": "SEC-02", "title": "论据", "order": 2, "required": True, "slots": ["SLT-02"]},
        {"id": "SEC-03", "title": "反例", "order": 3, "required": False, "slots": ["SLT-03"]},
        {"id": "SEC-04", "title": "收尾", "order": 4, "required": True, "slots": ["SLT-04"]},
    ]
    slots = [
        _slot("SLT-01", "结论", "SEC-01", "text", True,
              [{"op": "min_chars", "value": 60}, {"op": "max_chars", "value": 240}], 240),
        _slot("SLT-02", "论据分点", "SEC-02", "list", True,
              [{"op": "min_chars", "value": 300}, {"op": "max_chars", "value": 1200}], 1200),
        _slot("SLT-03", "反例", "SEC-03", "text", False,
              [{"op": "max_chars", "value": 400}], 400),
        _slot("SLT-04", "收尾", "SEC-04", "text", True,
              [{"op": "max_chars", "value": 200}], 200),
    ]
    acceptance = [
        {"id": "A-01", "description": "结论 100 字内说清立场，论据至少 2 条且各有来源或推理", "severity": "error"},
    ]
    return _spec("spec-qa", "问答", protocol_digest, sections, slots, acceptance)


def build(root: Path) -> dict:
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True)
    protocol = creator_protocol()
    protocol_digest = digest(protocol)
    graph = content_graph()
    longform = longform_spec(protocol_digest)
    cards = cards_spec(protocol_digest)
    qa = qa_spec(protocol_digest)
    files = {
        "protocol/nf-protocol-pack.json": canonical_text(protocol),
        "pipeline/main.nfg.json": canonical_text(graph),
        "spec/main.nfspec.json": canonical_text(longform),
        "spec/cards.nfspec.json": canonical_text(cards),
        "spec/qa.nfspec.json": canonical_text(qa),
        "assets/tone.md": TONE,
        "assets/glossary.json": canonical_text({"schema": "nf-glossary/1", "terms": [
            {"term": "钩子", "meaning": "开头三行内让读者看到自己的困境"},
            {"term": "多规格装配", "meaning": "同一份素材按不同交付规格装配成多种产物"},
        ]}),
        "docs/source-sample.md": SOURCE_SAMPLE,
    }
    for m in pack_modules():
        files["modules/" + m["id"] + ".json"] = canonical_text(m)
    for rel, text in files.items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        _write_lf(target, text)
    items = compute_items(root)
    manifest = {
        "schema": "nf-pack/1",
        "id": PACK_ID,
        "version": PACK_VERSION,
        "kind": "base",
        "title": "内容交付产线包",
        "description": "同一份素材 → 长文 / 图文卡片 / 问答；protocol + pipeline + 三份 md-spec + 8 个装配模块 + 语气与素材样例。",
        "items": items,
        "hashes": {"tree": tree_digest(items), "count": len(items)},
        "requires": [],
        "compat": {"min_app_version": "0.1.0", "schema_version": 1},
    }
    _write_lf(root / "nf-pack.json", json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    return manifest


def check(root: Path) -> list[str]:
    problems: list[str] = []
    manifest_path = root / "nf-pack.json"
    if not manifest_path.is_file():
        return ["缺少 nf-pack.json：" + str(manifest_path)]
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    recomputed = compute_items(root)
    if manifest.get("items") != recomputed:
        problems.append("items 与目录内容不一致（请重跑生成器）")
    expected_tree = tree_digest(recomputed)
    if manifest.get("hashes", {}).get("tree") != expected_tree:
        problems.append("hashes.tree 与实测不一致（请重跑生成器）")
    if manifest.get("hashes", {}).get("count") != len(recomputed):
        problems.append("hashes.count 与实测不一致（请重跑生成器）")
    for rel in ("protocol/nf-protocol-pack.json", "pipeline/main.nfg.json", "spec/main.nfspec.json",
                "spec/cards.nfspec.json", "spec/qa.nfspec.json"):
        if not (root / rel).is_file():
            problems.append("缺文件：" + rel)
    problems.extend(_check_modules(root))
    return problems


def _check_modules(root: Path) -> list[str]:
    """随包模块必须过 nf-module/1，且图里引用的模块必须在场（引用悬空 = 装配时才炸）。"""
    import jsonschema

    schema_path = Path(__file__).resolve().parents[2] / "schema" / "nf-module.schema.json"
    if not schema_path.is_file():
        return ["缺 schema：" + str(schema_path)]
    validator = jsonschema.Draft202012Validator(
        json.loads(schema_path.read_text(encoding="utf-8"))
    )
    problems: list[str] = []
    declared: set[str] = set()
    for path in sorted((root / "modules").glob("*.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        errs = list(validator.iter_errors(doc))
        if errs:
            problems.append(f"模块不过 nf-module/1：{path.name}：{errs[0].message}")
        declared.add(doc.get("id", ""))
    graph = json.loads((root / "pipeline" / "main.nfg.json").read_text(encoding="utf-8"))
    for node in graph.get("nodes", []):
        ref = (node.get("module_ref") or {}).get("id")
        if ref and ref not in declared:
            problems.append(f"图的模块引用悬空：{node.get('id')} → {ref}")
    return problems


def main() -> int:
    ap = argparse.ArgumentParser(description="生成/校验 creator-pack（内容交付产线包）")
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--check", action="store_true", help="只校验，不写盘")
    args = ap.parse_args()
    root = Path(args.out)
    if args.check:
        problems = check(root)
        if problems:
            for p in problems:
                print("FAIL:", p)
            return 1
        print("creator-pack OK:", root)
        return 0
    manifest = build(root)
    print("creator-pack 已生成：", root)
    print("  items:", len(manifest["items"]), " tree:", manifest["hashes"]["tree"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
