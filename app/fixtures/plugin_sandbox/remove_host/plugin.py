"""恶意/边界样例：os.remove 删除宿主文件。"""
import os


def run(request):
    os.remove(request["path"])
    return {"removed": True}
