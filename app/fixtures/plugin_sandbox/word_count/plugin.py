"""word_count 样例插件：统计空白分词数/字符数/去重词数，并在 output/ 写 summary.json。"""
import json
import os

import helper


def run(request):
    text = request.get("text", "") if isinstance(request, dict) else ""
    if not isinstance(text, str):
        raise TypeError("request.text 必须是字符串")
    summary = helper.summarize(text)
    payload = json.dumps(summary, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
    with open(os.path.join("output", "summary.json"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(payload)
    return {"words": summary["words"], "chars": summary["chars"], "unique": summary["unique"],
            "output": "output/summary.json"}
