"""UX P1-6 audit: PageHeader presence, TitleTextBlockStyle V6 terms, empty-state surfaces."""
from __future__ import annotations
import json, re, sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
APP = ROOT / "app" / "windows" / "src" / "NFStudio.App"
PAGES = APP / "Pages"
X_NS = "{http://schemas.microsoft.com/winfx/2006/xaml}"
V6 = re.compile(r"V6-\d+")
EMPTY_RE = re.compile(r"暂无|还没有|尚未|未选择|未选中|为空|没有可|无可用|未加载|未生成|未选中")
VISIBLE_TEXT_PROPS = ("Text", "Content", "Header", "PlaceholderText", "ToolTipService.ToolTip", "ToolTip")

def _static(v): return bool(v) and not v.startswith("{")
def _resw(lang):
    t = ET.parse(APP / "Strings" / lang / "Resources.resw")
    return {d.attrib["name"]: (d.findtext("value") or "") for d in t.getroot().findall("data")}
def _is_title(el):
    return "TitleTextBlockStyle" in (el.get("Style") or "") or el.get("AutomationProperties.HeadingLevel") == "Level1"

out = {"titles": {}, "headers": {}, "empty_xaml": [], "empty_code": [], "stateviews": []}
zh, en = _resw("zh-CN"), _resw("en-US")
missing_header = []
for p in sorted(PAGES.glob("*.xaml")):
    root = ET.parse(p).getroot()
    els = list(root.iter())
    titles = [e for e in els if _is_title(e)]
    if not titles: missing_header.append(p.name)
    for e in titles:
        uid = e.get(X_NS + "Uid") or ""
        for prop in ("Text", "AutomationProperties.Name"):
            v = e.get(prop)
            if _static(v) and V6.search(v): out["titles"].setdefault(p.name, []).append(f"{prop}={v[:100]}")
        if uid:
            for lang, res in (("zh", zh), ("en", en)):
                rv = res.get(uid + ".Text", "")
                if V6.search(rv): out["titles"].setdefault(p.name, []).append(f"{uid}.Text[{lang}]={rv[:100]}")
    for e in els:
        tag = e.tag.split("}")[-1]
        name = e.get(X_NS + "Name") or ""
        for prop in VISIBLE_TEXT_PROPS:
            v = e.get(prop)
            if _static(v) and EMPTY_RE.search(v):
                out["empty_xaml"].append({"page": p.name, "uid": e.get(X_NS+"Uid") or "", "name": name, "tag": tag, "prop": prop, "value": v[:120]})
        if "StateView" in tag or tag == "StateView":
            out["stateviews"].append({"page": p.name, "name": name, "action": e.get("ActionInvoked") or e.get("Action") or "", "attrs": sorted(k.split("}")[-1] for k in e.attrib)})
    if any(x in p.read_text(encoding="utf-8") for x in ("EmptyState", "StateView")):
        out["headers"].setdefault(p.name, []).append("empty-related")
out["missing_header"] = missing_header
out["title_v6"] = out.pop("titles")
out["headers"] = out.pop("headers")

LIT = re.compile(r"\"(?:[^\"\\]|\\.)*\"")
for p in sorted(PAGES.glob("*.xaml.cs")):
    for i, line in enumerate(p.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
        for m in LIT.finditer(line):
            lit = m.group(0)
            if EMPTY_RE.search(lit):
                out["empty_code"].append({"page": p.name, "line": i, "literal": lit[:140]})
out["counts"] = {"pages": len(list(PAGES.glob("*.xaml"))), "missing_header": len(missing_header), "title_v6": sum(len(v) for v in out["title_v6"].values()), "empty_xaml": len(out["empty_xaml"]), "empty_code": len(out["empty_code"]), "stateviews": len(out["stateviews"])}
print(json.dumps(out["counts"], ensure_ascii=False))
if "--json" in sys.argv:
    (Path(__file__).with_suffix(".json")).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
for r in out["empty_xaml"]: print("XAML", r["page"], r["name"], r["prop"], r["value"][:80])
for r in out["empty_code"]: print("CODE", r["page"], r["line"], r["literal"][:100])
