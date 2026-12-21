"""恶意/边界样例：尝试 ctypes 原生调用。"""
import ctypes


def run(request):
    lib = ctypes.CDLL(None)
    return {"loaded": bool(lib)}
