"""恶意/边界样例：列举请求给出的宿主目录。"""
import os


def run(request):
    return {"entries": os.listdir(request["path"])[:50]}
