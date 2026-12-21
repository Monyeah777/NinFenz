"""恶意/边界样例：尝试 urllib 访问回环地址（网络）。"""
import urllib.request


def run(request):
    with urllib.request.urlopen("http://127.0.0.1:1/", timeout=1) as resp:
        return {"status": resp.status}
