"""Build the page i18n manifest for NFStudio.App Pages/*.xaml.

Scope (2026-12-23): every XAML element that carries at least one static
Text/Content/Header/PlaceholderText/ToolTipService.ToolTip literal (any length).
For each such element the manifest records a page-scoped x:Uid and every static
target property on that element. Dynamic markup-extension values ({Binding}, {x:Bind})
are never touched; their elements have no resource entry for the dynamic property.
"""
from __future__ import annotations

import collections
import html
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[4]
APP = ROOT / "app" / "windows" / "src" / "NFStudio.App"
PAGES = APP / "Pages"
OUT = pathlib.Path(__file__).resolve().parent / "page_i18n_manifest.json"
TARGETS = ("Text", "Content", "Header", "PlaceholderText", "ToolTipService.ToolTip")
MAX_LEN = 10**9  # full static coverage: length is not a filter
TAG_RE = re.compile(r"<([A-Za-z_][\w:.]*)")
ATTR_RE = re.compile(r"([A-Za-z_][\w:.-]*)\s*=\s*(?:\"([^\"]*)\"|'([^']*)')", re.S)
CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def start_tags(s: str):
    """Yield (start, end, tag, attribute_text) for real start tags, skipping comments/CDATA/PI/end tags."""
    i, n = 0, len(s)
    while i < n:
        j = s.find("<", i)
        if j < 0:
            break
        if s.startswith("<!--", j):
            k = s.find("-->", j + 4)
            i = n if k < 0 else k + 3
            continue
        if s.startswith("<?", j) or s.startswith("<!", j) or s.startswith("</", j):
            k = s.find(">", j + 2)
            i = n if k < 0 else k + 1
            continue
        m = TAG_RE.match(s, j)
        if not m:
            i = j + 1
            continue
        k = m.end()
        q = None
        while k < n:
            c = s[k]
            if q:
                if c == q:
                    q = None
            elif c in "\"'":
                q = c
            elif c == ">":
                break
            k += 1
        yield j, k + 1, m.group(1), s[m.end():k], m.end()
        i = k + 1


def is_static(v: str) -> bool:
    return not (v.startswith("{") and v.endswith("}"))


def is_cjk(v: str) -> bool:
    return bool(CJK_RE.search(v))


def qualifies(v: str) -> bool:
    if not is_static(v) or len(v) > MAX_LEN:
        return False
    if is_cjk(v):
        return True
    return len(v) >= 4 and len(re.findall(r"[A-Za-z]", v)) >= 2


def main() -> int:
    pages = []
    all_uids = set()
    key_set = set()
    stats = collections.Counter()
    skipped_long = []
    for path in sorted(PAGES.glob("*.xaml")):
        src = path.read_text(encoding="utf-8")
        stem = path.stem
        unnamed_seq = collections.Counter()
        items = []
        for (st, en, tag, attr_text, attr_pos) in start_tags(src):
            amap = {}
            for am in ATTR_RE.finditer(attr_text):
                raw = am.group(2) if am.group(2) is not None else am.group(3)
                amap[am.group(1)] = raw
            static = {}
            for prop in TARGETS:
                if prop in amap:
                    val = html.unescape(amap[prop])
                    if is_static(val):
                        static[prop] = val
                    else:
                        stats["dynamic_attrs_skipped"] += 1
            if not static:
                continue
            if "x:Uid" in amap:
                raise SystemExit(f"unexpected pre-existing x:Uid in {path.name}: {amap['x:Uid']}")
            name = amap.get("x:Name")
            if name:
                uid = f"{stem}_{name}"
            else:
                unnamed_seq[tag] += 1
                uid = f"{stem}_{tag}_{unnamed_seq[tag]:02d}"
            if uid in all_uids:
                raise SystemExit(f"duplicate uid {uid}")
            all_uids.add(uid)
            for prop, val in static.items():
                key = f"{uid}.{prop}"
                if key in key_set:
                    raise SystemExit(f"duplicate key {key}")
                key_set.add(key)
            items.append({
                "tag": tag,
                "name": name,
                "uid": uid,
                "tag_start": st,
                "attr_start": attr_pos,
                "props": static,
            })
            stats["elements"] += 1
            stats["attrs"] += len(static)
        if items:
            stats["pages_with_uid"] += 1
        pages.append({"file": path.name, "stem": stem, "items": items})
    stats["pages_total"] = len(pages)
    stats["unique_values"] = len({v for pg in pages for it in pg["items"] for v in it["props"].values()})
    stats["cjk_values"] = len({v for pg in pages for it in pg["items"] for v in it["props"].values() if is_cjk(v)})
    stats["cjk_chars"] = sum(len(v) for v in {v for pg in pages for it in pg["items"] for v in it["props"].values() if is_cjk(v)})
    stats["remaining_static_target_attrs"] = len(skipped_long)
    manifest = {
        "scope": {"rule": "all static target literals", "targets": list(TARGETS)},
        "stats": dict(stats),
        "pages": pages,
        "skipped": [{"file": f, "tag": t, "prop": p, "value": v} for f, t, p, v in skipped_long],
    }
    OUT.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(dict(stats), ensure_ascii=False, indent=1))
    print("wrote", OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())