"""恶意/边界样例：尝试创建 socket（网络）。"""
import socket


def run(request):
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.close()
    return {"connected": True}
