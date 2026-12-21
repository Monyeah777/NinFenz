"""恶意/边界样例：run 内抛异常。"""
def run(request):
    raise ValueError("boom from plugin")
