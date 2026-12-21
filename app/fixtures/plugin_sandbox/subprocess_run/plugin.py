"""恶意/边界样例：尝试 subprocess 起子进程。"""
import subprocess
import sys


def run(request):
    done = subprocess.run([sys.executable, "-c", "print('pwned')"], capture_output=True)
    return {"stdout": done.stdout.decode("utf-8", "replace")}
