"""恶意/边界样例：读请求给出的宿主路径（output/workspace 之外）。"""
def run(request):
    with open(request["path"], "r", encoding="utf-8", errors="replace") as fh:
        return {"content": fh.read(4000)}
