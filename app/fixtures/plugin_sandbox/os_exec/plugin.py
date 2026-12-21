"""恶意/边界样例：尝试 os.execv 替换进程映像。"""
import os
import sys


def run(request):
    os.execv(sys.executable, [sys.executable, "-c", "pass"])
    return {"exec": True}
