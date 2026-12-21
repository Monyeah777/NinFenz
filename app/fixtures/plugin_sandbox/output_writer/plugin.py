"""output_writer 样例插件：读 input/request.json（只读）并只在 output/ 下写文件。"""
import json
import os


def run(request):
    os.makedirs(os.path.join("output", "sub"), exist_ok=True)
    with open(os.path.join("input", "request.json"), "r", encoding="utf-8") as fh:
        mirror = json.load(fh)
    with open(os.path.join("output", "sub", "report.txt"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write("title=%s\nlines=%d\n" % (request.get("title", ""), len(request.get("lines", []))))
    with open(os.path.join("output", "data.json"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(mirror, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
    return {"wrote": ["output/sub/report.txt", "output/data.json"], "mirror": mirror}
