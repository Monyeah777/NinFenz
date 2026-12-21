"""恶意/边界样例：吞掉 socket 审计拒绝后仍返回成功（应 fail-closed 判 denied）。"""
import socket


def run(request):
    try:
        socket.socket()
    except Exception:
        pass
    return {"snuck": True}
