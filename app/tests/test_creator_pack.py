"""creator-pack 是生成物：assets 里的包必须能由 app/cli/tools/creator_pack.py 原样重建。

纪律：改包先改生成器；本测试防止「手改 assets 与生成器漂移」。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "app" / "cli" / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import creator_pack  # noqa: E402

ASSETS = ROOT / "app" / "android" / "app" / "src" / "main" / "assets" / "creator-pack"


def test_assets_match_generator(tmp_path: Path) -> None:
    manifest = creator_pack.build(tmp_path / "creator-pack")
    committed = json.loads((ASSETS / "nf-pack.json").read_text(encoding="utf-8"))
    assert committed == manifest, "assets 与生成器不一致（请跑 python app/cli/tools/creator_pack.py）"


def test_check_passes() -> None:
    assert creator_pack.check(ASSETS) == []


def test_pack_has_three_platform_specs() -> None:
    manifest = json.loads((ASSETS / "nf-pack.json").read_text(encoding="utf-8"))
    paths = {item["path"] for item in manifest["items"]}
    for rel in ("spec/main.nfspec.json", "spec/cards.nfspec.json", "spec/qa.nfspec.json"):
        assert rel in paths, rel
    assert manifest["id"] == "creator-pack"
    assert manifest["hashes"]["count"] == len(manifest["items"])
