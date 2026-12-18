"""生成 V6-68 样例包 bundle：用 V6-17 向导 new_draft 产出 pack.json + 作者 contract.json。

运行：python -X utf8 app/fixtures/domain-pack-test/build_fixture.py
（不写核心：只调 domain_pack_wizard.new_draft；临时数据根用完即删）
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(REPO / "desktop" / "src"))
from core import domain_pack_wizard as w  # noqa: E402

PARAMS = {"domain": "测试甲域", "category": "测试甲域", "pack_id": "测试甲域包",
          "title": "测试甲域包", "description": "V6-68 域包契约测试样例（V6-17 向导真实草案）"}
CONTRACT = {
    "schema": "nf-domain-pack-contract/1",
    "description": "作者自备契约声明：样例断言 + 所需 op/capability + 兼容要求",
    "assertions": [
        {"id": "sample-items-nonempty", "file": "samples/sample_01.json", "path": "$.outputs.items",
         "op": "min_length", "value": 1, "message": "样例 outputs.items 至少 1 条",
         "fix": "在样例 outputs.items 写入至少 1 条口径条目"},
        {"id": "sample-pack-echo", "file": "samples/sample_01.json", "path": "$.pack",
         "op": "equals", "value": PARAMS["pack_id"]},
        {"id": "sample-module-declared", "file": "samples/sample_01.json", "path": "$.module",
         "op": "in", "value": ["测试甲域:M01", "测试甲域:M02"]},
        {"id": "sample-request-present", "file": "samples/sample_01.json", "path": "$.inputs.request",
         "op": "matches", "value": "^按本域口径"},
        {"id": "sample-events-nonempty", "file": "samples/sample_01.json", "path": "$.events",
         "op": "min_length", "value": 1},
    ],
    "reachability": {"ops": ["domain-pack-validate", "domain-pack-check"], "capabilities": ["edit", "pack"]},
    "compat": {"spec_version": "1.0.0", "requires": [
        {"name": "nf.domain-pack", "range": ">=1.0.0"},
        {"name": "nf.capability-index", "range": ">=1.0.0"},
        {"name": "optional-telemetry", "range": ">=1.0.0", "optional": True, "reason": "可选能力只给 warning，不阻塞"},
    ]},
}


def main() -> None:
    tmp = tempfile.mkdtemp(prefix="nf-dpt-fixture-")
    try:
        rec = w.new_draft(tmp, str(REPO), PARAMS, at="2026-12-17T00:00:00Z")
        rec = w.validate_draft(tmp, str(REPO), rec["id"], at="2026-12-17T00:00:00Z")
        assert rec["state"] == "validated" and rec["validation"]["ok"] is True, rec.get("validation")
        out = HERE / "sample-bundle"
        out.mkdir(parents=True, exist_ok=True)
        (out / "pack.json").write_text(json.dumps(rec, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8", newline="\n")
        (out / "contract.json").write_text(json.dumps(CONTRACT, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8", newline="\n")
        print("wrote", out, rec["id"], rec["draft_digest"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
