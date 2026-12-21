"""恶意/边界样例：向 sys.stderr 输出约 400KB。"""
import sys


def run(request):
    for _ in range(100):
        sys.stderr.write("E" * 4000)
        sys.stderr.flush()
    return {"printed": True}
