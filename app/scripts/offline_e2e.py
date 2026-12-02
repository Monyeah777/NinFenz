#!/usr/bin/env python3
"""离线 10+1 任务 E2E：只用本地 core，不联网。

跑：python app/scripts/offline_e2e.py
输出：单行 JSON（schema=nf-offline-e2e/1），失败 exit 1。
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


def _core() -> Path:
    for p in core_candidates():
        if p.is_file():
            return p
    raise SystemExit("找不到 nf-app-core（先 cargo build --release）")


CORE = _core()


def call(op: str, req: dict) -> dict:
    env = os.environ.copy()
    for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        env.pop(k, None)
    p = subprocess.run(
        [str(CORE), op, "--in", "-"],
        input=json.dumps(req, ensure_ascii=False).encode("utf-8"),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        timeout=60,
        check=False,
    )
    out = json.loads(p.stdout.decode("utf-8"))
    if p.returncode != 0 or not out.get("ok"):
        raise RuntimeError(f"{op} 失败 exit={p.returncode}: {out.get('error')}")
    return out["result"]


def main() -> int:
    steps: list[dict] = []
    tmp_root = ROOT / "app" / "core" / "target"
    tmp_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="nf-offline-", dir=tmp_root) as td:
        out = Path(td)

        draft = call("draft-create", {"title": "离线 E2E", "text": "# 开篇\n\n甲段\n\n## 结尾\n\n乙段"})
        steps.append({"id": 1, "name": "draft-create", "ok": draft["schema"] == "nf-draft/1"})

        draft = call("draft-block-op", {"draft": draft, "op": "insert", "index": 1,
                                       "block": {"id": "b_99", "type": "paragraph", "text": "插入段"}})
        steps.append({"id": 2, "name": "draft insert", "ok": len(draft["blocks"]) == 5})

        draft = call("draft-block-op", {"draft": draft, "op": "update", "block_id": "b_99",
                                       "block": {"type": "quote", "text": "改成引用"}})
        steps.append({"id": 3, "name": "draft update", "ok": draft["blocks"][1]["type"] == "quote"})

        draft = call("draft-block-op", {"draft": draft, "op": "move", "block_id": "b_99", "index": 0})
        steps.append({"id": 4, "name": "draft move", "ok": draft["blocks"][0]["id"] == "b_99"})

        draft = call("draft-block-op", {"draft": draft, "op": "delete", "block_id": "b_99"})
        steps.append({"id": 5, "name": "draft delete", "ok": len(draft["blocks"]) == 4})

        spec = call("draft-to-spec", {"draft": draft})
        steps.append({"id": 6, "name": "draft-to-spec", "ok": spec["schema"] == "nf-md-spec/1"})

        quick = call("quick-assemble", {"draft": draft})
        md = quick["markdown"]
        steps.append({"id": 7, "name": "quick-assemble", "ok": "开篇" in md and "乙段" in md})

        sug = {
            "schema": "nf-suggestion/1", "id": "s_offline", "kind": "rewrite",
            "target": {"draft_id": draft["id"], "block_ids": ["b_02"]},
            "patch": {"op": "replace", "block_id": "b_02",
                      "block": {"id": "b_02", "type": "paragraph", "text": "离线改写"}},
            "confidence": 80,
        }
        applied = call("suggestion-apply", {"draft": draft, "suggestion": sug})
        steps.append({"id": 8, "name": "suggestion-apply", "ok": applied["blocks"][1]["text"] == "离线改写"})

        diff = call("draft-diff", {"from": draft, "to": applied})
        steps.append({"id": 9, "name": "draft-diff", "ok": any(c["op"] == "changed" for c in diff["changes"])})

        (out / "exports").mkdir()
        exp = call("export", {"markdown": md, "plan": quick["plan"], "spec": spec,
                              "format": "md", "out_dir": str(out / "exports"), "manifest": True})
        steps.append({"id": 10, "name": "export md", "ok": (out / "exports" / "result.md").is_file()})

        pack_ok = call("pack-verify", {"root": str(ROOT / "app" / "android" / "app" / "src" / "main" / "assets" / "creator-pack")})
        steps.append({"id": 11, "name": "pack-verify", "ok": pack_ok.get("verdict") in ("pass", "warn")})

    summary = {"schema": "nf-offline-e2e/1", "passed": sum(1 for s in steps if s["ok"]), "total": len(steps), "steps": steps}
    print(json.dumps(summary, ensure_ascii=False, sort_keys=True))
    return 0 if all(s["ok"] for s in steps) else 1


if __name__ == "__main__":
    raise SystemExit(main())
