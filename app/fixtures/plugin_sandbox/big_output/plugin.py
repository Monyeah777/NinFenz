"""恶意/边界样例：往 output/blob.bin 写 4096 字节（超小上限时应 output_limit）。"""
import os


def run(request):
    with open(os.path.join("output", "blob.bin"), "wb") as fh:
        fh.write(b"Z" * 4096)
    return {"bytes": 4096}
