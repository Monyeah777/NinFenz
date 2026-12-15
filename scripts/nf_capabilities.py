#!/usr/bin/env python
"""V6-04 统一能力注册表生成器（nf-capability-registry/1）。

源：dispatch（经 scripts/nf_tools.py 读）+ protocol/capabilities.json（授权桶）+ CLI 文档覆盖。
`--write` 写 app/capability-registry.json；`--check` 逐字节挡漂移；`--show NAME` 打一条能力。
registry_digest = 除该字段外整对象的 canonical sha256（app/cli/nf_app/canonical.py）。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))
if str(ROOT / "app" / "cli") not in sys.path:
    sys.path.insert(0, str(ROOT / "app" / "cli"))

import nf_tools  # noqa: E402
from nf_app.canonical import canonical_bytes  # noqa: E402

OUT = ROOT / "app" / "capability-registry.json"
CAPS = ROOT / "protocol" / "capabilities.json"
VERSION = "cap-reg-2026-12-15.1"

# V6-04 S5：examples 是契约（先给少数只读 op 一个能过 input_schema 的例子，其余留欠账）。
EXAMPLES = {
    "canonical": [{"name": "canonical-basic", "input": {"value": {"a": 1}}}],
    "capability-get": [{"name": "capability-get-assemble-run", "input": {"name": "assemble-run"}}],
}


def build() -> dict:
    payload = nf_tools.build(ROOT)
    caps = json.loads(CAPS.read_text(encoding="utf-8")).get("capabilities", {})
    entries = []
    for o in sorted(payload["ops"], key=lambda x: x["name"]):
        name = o["name"]
        se = o.get("side_effect") or "unknown"
        if se not in ("none", "fs_write"):
            raise SystemExit("op %s 的 side_effect 未分类（unknown 不入场）" % name)
        # 只读 = 无能力桶 + side_effect none。带 capability 桶的 op 是需授权动作
        #（如 order-release 是纯内存变换 side_effect=none，但属于 run 能力 → 不是 read-only）。
        cap = caps.get(name)
        read_only = se == "none" and not cap
        if se == "fs_write" and not cap:
            raise SystemExit("写 op %s 没有 capability 桶（风险/授权不可缺席）" % name)
        fields = list(o.get("request_fields") or [])
        inp = {"type": "object", "properties": {f: {} for f in fields}, "additionalProperties": True}
        entries.append({
            "name": name,
            "title": name,
            "summary": "%s（%s）" % (name, o.get("request", "")[:120]),
            "input_schema": inp,
            "output_schema": None,
            "annotations": {
                "readOnlyHint": read_only,
                "destructiveHint": False,
                "idempotentHint": read_only,
                "openWorldHint": False,
            },
            "side_effect": se,
            "capability": cap,
            "consent_required": not read_only,
            "status": "active",
            "deprecated": False,
            "replaced_by": None,
            "surfaces": {
                "cli": {"command": name} if o.get("documented") else None,
                "mcp": {"tool": "nf_op"} if read_only else None,
                "ui": None,
                "tui": None,
                "nf_tools": True,
            },
            "examples": EXAMPLES.get(name, []),
            "errors": [],
        })
    doc = {"schema": "nf-capability-registry/1", "version": VERSION, "entries": entries}
    d = hashlib.sha256(canonical_bytes(doc)).hexdigest()
    doc["registry_digest"] = d
    return doc


def render(doc: dict) -> str:
    return json.dumps(doc, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"


def validate(doc: dict) -> list[str]:
    errs: list[str] = []
    names = [e.get("name") for e in doc.get("entries", [])]
    if len(names) != len(set(names)):
        errs.append("entries[].name 重复")
    body = {k: v for k, v in doc.items() if k != "registry_digest"}
    want = hashlib.sha256(canonical_bytes(body)).hexdigest()
    if doc.get("registry_digest") != want:
        errs.append("registry_digest 不符：%s != %s" % (doc.get("registry_digest"), want))
    for e in doc.get("entries", []):
        if e.get("side_effect") == "fs_write" and not e.get("capability"):
            errs.append("%s：写能力缺 capability 桶" % e.get("name"))
        if (e.get("capability") or e.get("side_effect") == "fs_write") and not e.get("consent_required"):
            errs.append("%s：需授权动作 consent_required 必须 true" % e.get("name"))
        if not e.get("capability") and e.get("side_effect") == "none" and e.get("annotations", {}).get("readOnlyHint") is not True:
            errs.append("%s：只读能力 readOnlyHint 必须 true" % e.get("name"))
    return errs




def drift(doc: dict) -> list[str]:
    """V6-04：registry ↔ nf-tools 视图漂移检查（同 op 集、side_effect、request_fields、cli documented）。"""
    errs: list[str] = []
    nft_path = ROOT / "app" / "nf-tools.json"
    if not nft_path.is_file():
        return ["缺 app/nf-tools.json（先跑 scripts/nf_tools.py --write）"]
    nft = json.loads(nft_path.read_text(encoding="utf-8"))
    if nft.get("registry_digest") != doc.get("registry_digest"):
        errs.append("nf-tools.registry_digest != registry_digest")
    ops = {o["name"]: o for o in nft.get("ops", [])}
    names = {e["name"] for e in doc.get("entries", [])}
    for e in doc.get("entries", []):
        name = e["name"]
        o = ops.get(name)
        if o is None:
            errs.append("registry entry 无 nf-tools op 行：%s" % name); continue
        if o.get("side_effect") != e.get("side_effect"):
            errs.append("%s: side_effect drift" % name)
        props = set((e.get("input_schema") or {}).get("properties", {}))
        if props != set(o.get("request_fields") or []):
            errs.append("%s: input_schema.properties != request_fields" % name)
        if bool(e.get("surfaces", {}).get("cli")) != bool(o.get("documented")):
            errs.append("%s: surfaces.cli drift vs documented" % name)
    for name in sorted(set(ops) - names):
        errs.append("nf-tools op 无 registry entry：%s" % name)
    return errs

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--show", metavar="NAME")
    a = ap.parse_args(argv)
    doc = build()
    errs = validate(doc)
    if errs:
        print("registry 自检失败：" + "; ".join(errs[:5])); return 3
    if a.show:
        for e in doc["entries"]:
            if e["name"] == a.show:
                print(json.dumps(e, ensure_ascii=False, indent=1)); return 0
        print("未知条目：" + a.show); return 2
    if a.write:
        OUT.write_text(render(doc), encoding="utf-8", newline="\n")
        print("wrote %s (%d entries, digest %s)" % (OUT.name, len(doc["entries"]), doc["registry_digest"][:16]))
    if a.check:
        if not OUT.is_file():
            print("missing %s; run --write" % OUT); return 1
        if OUT.read_text(encoding="utf-8") != render(doc):
            print("%s 与真源不一致；跑 --write" % OUT); return 1
        derrs = drift(doc)
        if derrs:
            print("registry drift：" + "; ".join(derrs[:8])); return 1
        print("registry --check ok (%d entries, digest %s)" % (len(doc["entries"]), doc["registry_digest"][:16]))
        return 0
    if not a.write and not a.check:
        print("entries=%d digest=%s" % (len(doc["entries"]), doc["registry_digest"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
