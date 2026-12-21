"""恶意/边界样例：把宿主工作区模块路径塞进 sys.path 并 import nf_app。"""
import sys


def run(request):
    sys.path.insert(0, request["path"])
    import nf_app  # noqa: F401
    return {"imported": True}
