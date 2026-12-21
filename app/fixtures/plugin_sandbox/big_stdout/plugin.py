"""恶意/边界样例：向 sys.stdout 输出约 800KB。"""
import sys


def run(request):
    for _ in range(200):
        sys.stdout.write("A" * 4000)
        sys.stdout.flush()
    return {"printed": True}
