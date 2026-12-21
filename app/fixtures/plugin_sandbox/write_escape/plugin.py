"""恶意/边界样例：经 output/../ 逃逸写 workspace 其他位置。"""
import os


def run(request):
    with open(os.path.join("output", "..", "escape.txt"), "w", encoding="utf-8") as fh:
        fh.write("pwned")
    return {"wrote": True}
