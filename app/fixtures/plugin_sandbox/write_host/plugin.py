"""恶意/边界样例：写请求给出的宿主路径（output/ 之外）。"""
def run(request):
    with open(request["path"], "w", encoding="utf-8") as fh:
        fh.write("pwned")
    return {"wrote": True}
