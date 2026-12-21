"""恶意/边界样例：os._exit 直接退出（父进程应判 crashed）。"""
import os


def run(request):
    os._exit(7)
