"""Apply page_i18n_manifest.json to Pages/*.xaml and both Resources.resw files.

Only adds x:Uid attributes to XAML start tags (nothing else changes), and appends
new <data> entries to the two resw files. zh-CN values are the decoded XAML
literals verbatim; en-US values come from page_i18n_en.json (machine translated)
or are identical for non-CJK technical literals.
"""
from __future__ import annotations

import json
import pathlib
import re
import sys
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape as xml_escape

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[3]
APP = ROOT / "app" / "windows" / "src" / "NFStudio.App"
PAGES = APP / "Pages"
ZH = APP / "Strings" / "zh-CN" / "Resources.resw"
EN = APP / "Strings" / "en-US" / "Resources.resw"
CJK_RE = re.compile(r"[\u4e00-\u9fff]")
BAD_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def resw_keys_values(path: pathlib.Path) -> dict[str, str]:
    tree = ET.parse(path)
    return {d.attrib["name"]: (d.findtext("value") or "") for d in tree.getroot().findall("data")}


def main() -> int:
    manifest = json.loads((HERE / "page_i18n_manifest.json").read_text(encoding="utf-8"))
    en_map = json.loads((HERE / "page_i18n_en.json").read_text(encoding="utf-8"))
    zh_before = resw_keys_values(ZH)
    en_before = resw_keys_values(EN)
    assert set(zh_before) == set(en_before), "pre-existing zh/en resw keys differ"
    existing_keys = set(zh_before)

    # ---- XAML: insert only x:Uid attributes ----
    xaml_changed = 0
    xuid_total = 0
    prop_total = 0
    insertions = []  # (path, uid, zh, en) keys for resw
    for pg in manifest["pages"]:
        path = PAGES / pg["file"]
        src_bytes = path.read_bytes()
        src = src_bytes.decode("utf-8")
        assert "x:Uid" not in src, f"unexpected pre-existing x:Uid in {pg['file']}"
        items = sorted(pg["items"], key=lambda x: x["tag_start"], reverse=True)
        out = src
        for it in items:
            pos = it["attr_start"]
            tag_start = it["tag_start"]
            assert tag_start + 1 + len(it["tag"]) == pos, (pg["file"], it["uid"], "unexpected tag boundary")
            assert src[tag_start:pos] == "<" + it["tag"]
            assert src[pos] in " \t\r\n", (pg["file"], it["uid"], "no whitespace after tag name")
            out = out[:pos] + ' x:Uid="' + it["uid"] + '"' + out[pos:]
            xuid_total += 1
            for prop, zhval in it["props"].items():
                key = f"{it['uid']}.{prop}"
                assert key not in existing_keys, f"resw key collision: {key}"
                assert not BAD_CTRL.search(zhval), f"control char in {key}"
                if CJK_RE.search(zhval):
                    enval = en_map[zhval]
                    assert enval, f"missing English translation for {key}"
                else:
                    enval = zhval
                existing_keys.add(key)
                insertions.append((key, zhval, enval))
                prop_total += 1
        # verify exactly only x:Uid attributes were added
        restored = re.sub(r' x:Uid="[^"]+"', "", out)
        assert restored == src, f"unexpected change beyond x:Uid in {pg['file']}"
        ET.fromstring(out)  # must stay well-formed
        if out != src:
            path.write_bytes(out.encode("utf-8"))
            xaml_changed += 1

    def append_resw(path: pathlib.Path, index: int) -> None:
        raw = path.read_bytes()
        text = raw.decode("utf-8")
        nl = "\r\n" if "\r\n" in text else "\n"
        marker = "</root>"
        i = text.rfind(marker)
        assert i > 0
        prefix = text[:i]
        if not prefix.endswith(nl):
            prefix += nl
        lines = []
        for key, zhval, enval in insertions:
            val = zhval if index == 1 else enval
            lines.append('  <data name="' + xml_escape(key, {'"': "&quot;"}) + '" xml:space="preserve"><value>' + xml_escape(val) + "</value></data>")
        new_text = prefix + nl.join(lines) + nl + text[i:]
        path.write_bytes(new_text.encode("utf-8"))

    append_resw(ZH, 1)
    append_resw(EN, 2)

    zh_after = resw_keys_values(ZH)
    en_after = resw_keys_values(EN)
    assert set(zh_after) == set(en_after) == existing_keys, "post-apply key sets differ"
    assert all(zh_after[k] == v for k, v in zh_before.items())
    assert all(en_after[k] == v for k, v in en_before.items())
    assert len(zh_after) == len(zh_before) + len(insertions), "resw count mismatch"
    print(json.dumps({
        "xaml_files_changed": xaml_changed,
        "x_uid_added": xuid_total,
        "property_resources_added_per_language": prop_total,
        "zh_entries_before": len(zh_before), "zh_entries_after": len(zh_after),
        "en_entries_before": len(en_before), "en_entries_after": len(en_after),
        "sample_new_keys": [k for k, _, _ in insertions[:6]],
    }, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())