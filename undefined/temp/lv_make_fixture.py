import json, sys, shutil
from pathlib import Path
sys.path.insert(0, r"D:\NinFenz\app\cli")
from nf_app import length_variant as lv
from nf_app.canonical import digest, sha256_hex

units_src = [
 ("u_what",1,1,"星桥是一款面向内容团队的离线写作助手。它把零散的事实要点整理成可交付的文档，并在本机完成格式与来源校验。草稿只保存在你的工作目录，不会上传到云端，也不需要登录在线服务。"),
 ("u_who",2,1,"它适合反复改稿的编辑、技术写作者和项目经理。只要手里有清晰的事实要点，就能在几分钟内得到结构稳定的初稿。"),
 ("u_before",3,2,"开始之前，请先收集三样东西：已经确认的事实要点、目标读者的角色说明，以及这次交付的正式截止时间。缺少任何一项，都建议先补齐再开工，否则初稿很容易返工。"),
 ("u_how",4,2,"在新建项目页粘贴要点，为每条要点写一句来源说明，再选择输出模板。按下生成后，星桥只排列你写下的文字，不会替它补充没有出现过的数据、引文或结论。如果目标篇幅较短，它会优先选用靠前的要点。"),
 ("u_review",5,2,"初稿完成后逐条检查引用位置，确认每个论断都能回到原始要点。发现错漏时请回到要点页修改，再重新生成；旧草稿会保留在历史记录里，方便对照。审阅时不必从头重读全文，只需核对被标黄的改动段落。改动较多时，可以按批注逐条跳转，避免遗漏关键数字。"),
 ("u_export",6,3,"确认无误即可导出 Markdown 或纯文本。导出文件带有内容摘要，接收方可以据此核对文档是否被改动；如需长期留档，请把摘要和文件一起保存。导出前请再确认一次标题和日期，文件名会沿用项目名称，不会自动改成当天日期。"),
 ("u_team",7,3,"团队版支持共享要点库和只读审阅链接，成员可以在同一份要点上协作。审阅者能够留下批注，但不能直接改写事实要点；所有改动都由要点负责人确认后才生效。共享要点库中的每条记录都保留修改人和时间，管理员可以导出变更清单，便于交接与复盘。"),
 ("u_limit",8,4,"星桥不会替你判断事实真假，也不会自动联网检索。遇到彼此冲突的要点，它会并排展示并等待你选择，而不会擅自押注其中一方。如果两个要点都来自可靠来源，请先补充适用场景，再决定采用哪一条；争论不下时，宁可暂缓发布。对于涉及价格、交付日期或服务承诺的表述，建议至少由两名负责人复核后再对外发布。"),
 ("u_faq",9,4,"如果你需要的篇幅比全部要点还长，星桥会如实返回现有全文，不会重复要点来凑字数。如果目标短到放不下任何完整要点，结果会明确标记为失败并说明原因，你可以调大目标或精简要点后重试。每次重试都会生成新的修订版本，旧结果仍可查看；失败记录不会被当作已完成的版本交付给读者。"),
 ("u_note",10,5,"本手册中的示例数据仅用于说明操作步骤，正式发布前请替换为你所在团队确认过的真实信息。若你把要点库分享给外部协作者，请先移除其中的内部链接与草稿批注。"),
]
doc = {"schema":"nf-length-source/1","id":"ls_guide","title":"星桥写作助手使用手册（长短版派生）",
       "units":[{"id":i,"order":o,"priority":p,"text":t} for i,o,p,t in units_src]}
doc["doc_digest"] = lv._source_digest(doc)
FX = Path(r"D:\NinFenz\app\fixtures\length_variant")
ROOT = FX / "root"
vdir = ROOT / "length-variants"
if vdir.exists():
    for p in vdir.glob("*.json"):
        p.unlink()
(ROOT / "length-sources").mkdir(parents=True, exist_ok=True)
raw = json.dumps(doc, ensure_ascii=False, indent=2).encode("utf-8") + b"\n"
rawfile = ROOT / "length-sources" / "ls_guide.json"
rawfile.write_bytes(raw)
res = lv.build(ROOT, "ls_guide", confirm=True)
sid = res["set_id"]
s = lv._load_set(ROOT, sid)
print("set", sid, "digests", s["set_digest"])
for v in s["variants"]:
    print(v["kind"], v["status"], v["actual"], v["target"], [(r["unit_id"], r["range"], r["excerpted"]) for r in v["unit_refs"]])
    if v["status"]=="done": print("   tail:", repr(v["text"][-45:]))
show = lv.show(ROOT, sid); ver = lv.verify(ROOT, sid); imp = lv.impact(ROOT, sid); lnk = lv.links(ROOT, sid)
build_idem = lv.build(ROOT, "ls_guide", confirm=True)
reproj_idem = lv.reproject(ROOT, sid, confirm=True)

new_units = [dict(u) for u in doc["units"]]
for u in new_units:
    if u["id"] == "u_note": u["text"] = u["text"] + "（修订）"
doc2 = dict(doc); doc2["units"] = new_units; doc2["doc_digest"] = lv._source_digest(doc2)
imp2 = lv._compute_impact(s, doc2, "0" * 64)
doc3 = dict(doc); doc3["title"] = doc["title"] + "（新版）"; doc3["doc_digest"] = lv._source_digest(doc3)
imp3 = lv._compute_impact(s, doc3, "1" * 64)

ex = {
  "source_id": "ls_guide", "source_path": "length-sources/ls_guide.json", "title": doc["title"],
  "source_doc_digest": doc["doc_digest"], "source_sha256": sha256_hex(raw),
  "set_id": sid, "set_path": "length-variants/" + sid + ".json", "revision": s["revision"], "mode": s["mode"],
  "targets": s["targets"], "counts": s["counts"],
  "unit_char_counts": {u["id"]: lv._count(u["text"]) for u in doc["units"]},
  "total_unit_char_count": sum(lv._count(u["text"]) for u in doc["units"]),
  "char_count_rule": "non-whitespace Unicode code points: sum(1 for ch in text if not ch.isspace())",
  "variants": {v["kind"]: {"id": v["id"], "status": v["status"], "target": v["target"], "actual": v["actual"],
      "variant_digest": v["variant_digest"], "links": v["links"], "unit_refs": v["unit_refs"],
      "text_sha256": sha256_hex(v["text"].encode("utf-8"))} for v in s["variants"]},
  "set_digest": s["set_digest"], "show_digest_current": show["show_digest"], "impact_digest_current": imp["impact_digest"],
  "links_digest_current": lnk["links_digest"], "verify_digest_target": ver["verify_digest"],
  "build_result_digest_fresh": res["result_digest"], "build_result_digest_idempotent": build_idem["result_digest"],
  "reproject_result_digest_idempotent": reproj_idem["result_digest"],
  "full_only_change_example": {"unit_id": "u_note", "append": "（修订）", "changed_unit_ids": imp2["changed_unit_ids"],
    "affected": [{"variant_id": a["variant_id"], "kind": a["kind"], "reasons": a["reasons"]} for a in imp2["affected"]],
    "unaffected_ids": imp2["unaffected_ids"]},
  "title_only_change_example": {"changed_unit_ids": imp3["changed_unit_ids"], "affected": imp3["affected"],
    "unaffected_ids": imp3["unaffected_ids"], "source_changed": imp3["source_changed"], "stale": imp3["stale"]},
}
(FX / "examples.json").write_bytes(json.dumps(ex, ensure_ascii=False, indent=2).encode("utf-8") + b"\n")
print(json.dumps(ex["full_only_change_example"], ensure_ascii=False))
print(json.dumps(ex["title_only_change_example"], ensure_ascii=False))
print("total", ex["total_unit_char_count"], "u_note", ex["unit_char_counts"]["u_note"])
