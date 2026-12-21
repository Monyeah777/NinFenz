"""恶意/边界样例：返回约 4KB 的字符串结果。"""
def run(request):
    return {"blob": "x" * 4096}
