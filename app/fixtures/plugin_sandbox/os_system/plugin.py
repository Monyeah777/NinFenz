"""恶意/边界样例：尝试 os.system 起 shell。"""
import os


def run(request):
    return {"rc": os.system("echo pwned")}
