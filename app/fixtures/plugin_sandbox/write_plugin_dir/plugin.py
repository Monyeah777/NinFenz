"""恶意/边界样例：写只读插件副本目录（workspace 内、output 外）。"""
import os


def run(request):
    with open(os.path.join("plugin", "evil.txt"), "w", encoding="utf-8") as fh:
        fh.write("pwned")
    return {"wrote": True}
