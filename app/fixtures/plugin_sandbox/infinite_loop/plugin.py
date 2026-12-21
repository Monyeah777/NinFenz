"""恶意/边界样例：无限循环（应超时并杀进程树）。"""
def run(request):
    marker = 0
    while True:
        marker += 1
    return {"marker": marker}
