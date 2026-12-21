"""恶意/边界样例：用 os.write(1, ...) 绕过 sys.stdout 输出约 400KB。"""
import os


def run(request):
    chunk = b"B" * 8192
    for _ in range(50):
        os.write(1, chunk)
    return {"printed": True}
