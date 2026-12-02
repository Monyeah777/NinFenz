"""站点内部引用必须可达（英文页曾有一批裸文件名指向站点根，等于对外 404）。

为什么值得有闸：`site/` 是本仓对外的第一跳（尤其 `/en/` 里的 agent 入口）。断链不会让任何门禁红，
但会让"照文档走"的访客直接撞 404。判据只查相对链接与站内绝对链接，外链不联网验证。
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SITE = ROOT / "site"
REF = re.compile(r'(?:href|src)="([^"#?]+)(?:[?#][^"]*)?"')


def _resolve(page: Path, target: str) -> Path:
    if target.startswith("/"):
        resolved = (SITE / target.lstrip("/"))
    else:
        resolved = (page.parent / target)
    resolved = resolved.resolve()
    return resolved / "index.html" if resolved.is_dir() else resolved


def test_no_broken_internal_links() -> None:
    pages = sorted(SITE.rglob("*.html"))
    assert pages, "site/ 下没找到页面"
    missing: list[tuple[str, str]] = []
    for page in pages:
        text = page.read_text(encoding="utf-8", errors="replace")
        for m in REF.finditer(text):
            target = m.group(1)
            if target.startswith(("http://", "https://", "mailto:", "//", "data:", "javascript:")):
                continue
            if not _resolve(page, target).exists():
                missing.append((str(page.relative_to(ROOT)), target))
    assert not missing, "站内断链：\n" + "\n".join(f"  {p} -> {t}" for p, t in missing[:20])
