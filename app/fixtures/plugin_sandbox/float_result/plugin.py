"""恶意/边界样例：返回浮点数（canonical JSON 禁止）。"""
def run(request):
    return {"v": 1.5}
