#!/usr/bin/env python3
"""V6-37 形态专用预览夹具生成器（生成物，请勿手改）。

运行：
    python scripts/gen_form_preview_fixtures.py --write
    python scripts/gen_form_preview_fixtures.py --check

用真实 Rust core op 链生成确定性夹具（不 mock）：
    point-create x3 -> projection-create -> card-project -> qa-generate -> preview-build x3
产物（app/fixtures/form-previews/）：
    graph_longform.json   (nf-projection-graph/1，真实 source graph)
    deck_cards.json       (nf-card-deck/1，真实 card deck：cover + 一卡一点 + sources)
    qaset_qa.json         (nf-qa-set/1，真实 qa set)
    preview_longform.json (nf-form-preview/1 view=blocks)
    preview_cards.json    (nf-form-preview/1 view=pages，默认 page_capacity=3 分页)
    preview_qa.json       (nf-form-preview/1 view=list)
--write 写入；--check 在临时目录重新生成并逐字节比对（漂移 exit 1）。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

_SRC_DIR = Path(__file__).resolve().parents[1] / "desktop" / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))
from core import atomic_write  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "app" / "fixtures" / "form-previews"
AT = "2026-12-17T20:10:00+08:00"
BY = "v6-37-fixtures"
POINTS = [
    ("结论", "批处理让单件处理成本从 4.7 元降到 3.2 元，下降 32%。"),
    ("原因", "人工录入工时从每批 120 分钟降到 43 分钟，返工率从 8% 降到 2%。"),
    ("边界", "适合字段结构稳定、可按批回滚的任务；逐单确认的例外流程仍保留逐单入口。"),
]
GRAPH_TITLE = "成本简报：批处理降本 32%"


def _core_binary() -> Path:
    env = os.environ.get("NF_APP_CORE")
    cands = [Path(env)] if env else []
    cands += [ROOT / "app" / "core" / "target" / "release" / "nf-app-core.exe",
              ROOT / "app" / "core" / "target" / "debug" / "nf-app-core.exe"]
    for c in cands:
        if c.is_file():
            return c
    raise SystemExit("找不到 nf-app-core（先 cargo build --release，或设 NF_APP_CORE）")


def _render(doc) -> str:
    return json.dumps(doc, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def generate(tmp: Path) -> dict[str, str]:
    """在临时目录走真实 core op 链，返回 {fixture filename: 规范化 JSON 文本}。"""
    binary = tmp / "nf-app-core.exe"
    shutil.copy2(_core_binary(), binary)  # ENV-01：复制到系统临时目录再执行
    root = tmp / "root"
    root.mkdir(parents=True, exist_ok=True)

    def call(op: str, req: dict) -> dict:
        payload = json.dumps(req, ensure_ascii=False).encode("utf-8")
        p = subprocess.run([str(binary), op, "--in", "-"], input=payload,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=180, check=False)
        try:
            env = json.loads(p.stdout.decode("utf-8"))
        except Exception as exc:  # pragma: no cover
            raise SystemExit(f"core {op} 输出不是 JSON：{p.stdout[:300]!r} {p.stderr[:300]!r} ({exc})；请核对 core 可执行文件与参数后重试")
        if env.get("exit") != 0:
            raise SystemExit(f"core {op} 失败：{json.dumps(env.get('error') or env, ensure_ascii=False)[:1200]}；请核对 core 可执行文件、输入与仓库根后重试")
        return env["result"]

    points = []
    for i, (title, statement) in enumerate(POINTS):
        ev = root / "evidence" / f"evidence-{i}.md"
        ev.parent.mkdir(parents=True, exist_ok=True)
        atomic_write.write_text(ev, f"证据摘录 {i + 1}：{statement}\n")
        digest = hashlib.sha256(ev.read_bytes()).hexdigest()
        r = call("point-create", {
            "root": str(root), "title": title, "statement": statement,
            "source": {"input_refs": [{"kind": "file", "id": f"evidence-{i}.md", "digest": digest, "locator": f"evidence/evidence-{i}.md"}]},
            "confirm": True, "at": AT, "by": BY,
        })
        points.append(r["point"])

    sources = [{"id": f"src_{i}", "kind": "point_unit", "ref": p["id"]} for i, p in enumerate(points)]
    placements = [
        {"id": "pl_lead", "form": "longform", "unit_id": "lead", "path": "lead.summary[0]", "source_id": "src_0"},
    ]
    for j in range(len(points)):
        placements.append({"id": f"pl_body_{j}", "form": "longform", "unit_id": "body",
                           "path": f"body.paragraph[{j}]", "source_id": f"src_{j}"})
    g = call("projection-create", {
        "root": str(root),
        "graph": {"title": GRAPH_TITLE, "delivery_form_ids": ["longform", "cards", "qa"],
                  "sources": sources, "placements": placements},
        "confirm": True, "at": AT, "by": BY,
    })
    graph = g["graph"]
    gid = g["graph_id"]
    d = call("card-project", {"root": str(root), "graph_id": gid, "confirm": True, "at": AT, "by": BY})
    deck = d["deck"]
    q = call("qa-generate", {"root": str(root), "graph_id": gid, "confirm": True, "at": AT, "by": BY})
    qaset = q["set"]

    out: dict[str, str] = {
        "graph_longform.json": _render(graph),
        "deck_cards.json": _render(deck),
        "qaset_qa.json": _render(qaset),
    }
    for form, filename, artifact in (
        ("longform", "preview_longform.json", graph),
        ("cards", "preview_cards.json", deck),
        ("qa", "preview_qa.json", qaset),
    ):
        preview = call("preview-build", {"artifact": artifact, "form_id": form, "format": "md"})
        out[filename] = _render(preview)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="V6-37 form-previews fixtures --write/--check")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--write", action="store_true", help="生成/更新 app/fixtures/form-previews/*.json")
    g.add_argument("--check", action="store_true", help="临时目录重新生成并逐字节比对")
    args = ap.parse_args(argv)
    with tempfile.TemporaryDirectory(prefix="v637-fixtures-") as td:
        out = generate(Path(td))
    if args.write:
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        for name, text in sorted(out.items()):
            atomic_write.write_text(OUT_DIR / name, text)
            print("wrote app/fixtures/form-previews/" + name)
        return 0
    bad = []
    for name, text in sorted(out.items()):
        p = OUT_DIR / name
        if not p.is_file():
            bad.append(f"缺 {name}")
            continue
        if p.read_text(encoding="utf-8") != text:
            bad.append(f"漂移 {name}")
    if bad:
        print("✗ form-previews fixtures --check: " + "; ".join(bad), file=sys.stderr)
        return 1
    print("== form-previews fixtures --check == 一致（%d files）" % len(out))
    return 0


if __name__ == "__main__":
    for _stream in (sys.stdout, sys.stderr):
        if hasattr(_stream, "reconfigure"):
            _stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())
